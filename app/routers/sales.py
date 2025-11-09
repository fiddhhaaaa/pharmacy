from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc
from typing import List, Optional
import pandas as pd
import io
from app.database import get_db
from app.models import Medicine, SalesData, Stock
from app.schemas import SalesDataResponse, SalesDataCreate
from app.services.prediction import PredictionService
from app.services.alert import AlertService  # ✅ NEW IMPORT

router = APIRouter(prefix="/api/sales", tags=["Sales Management"])


# ==================== CREATE ====================
@router.post("/upload")
async def upload_sales_data(
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """
    Upload sales data CSV:
    1. Insert sales data
    2. Update stock levels (reduce by quantity sold)
    3. Generate predictions automatically
    4. Generate alerts (low stock & expiry)  # ✅ NEW
    """
    
    if not file.filename.endswith(('.csv', '.xlsx')):
        raise HTTPException(status_code=400, detail="Only CSV or Excel files allowed")
    
    try:
        contents = await file.read()
        
        if file.filename.endswith('.csv'):
            df = pd.read_csv(io.BytesIO(contents))
        else:
            df = pd.read_excel(io.BytesIO(contents))
        
        # Validate columns
        required_cols = ['Product_Name', 'Week', 'Year', 'Week_Number', 'Total_Quantity']
        if not all(col in df.columns for col in required_cols):
            raise HTTPException(
                status_code=400, 
                detail=f"Missing required columns. Need: {', '.join(required_cols)}"
            )
        
        sales_inserted = 0
        stocks_updated = 0
        skipped = []
        
        for _, row in df.iterrows():
            product_name = row['Product_Name']
            
            # Find medicine
            medicine = db.query(Medicine).filter(
                Medicine.medicine_name == product_name
            ).first()
            
            if not medicine:
                skipped.append(product_name)
                continue
            
            # Create week identifier
            week_identifier = f"{int(row['Year'])}-W{int(row['Week_Number']):02d}"
            
            # Check for duplicate entry
            existing = db.query(SalesData).filter(
                SalesData.medicine_id == medicine.medicine_id,
                SalesData.week_identifier == week_identifier
            ).first()
            
            if existing:
                # Update existing record
                existing.quantity_sold = int(row['Total_Quantity'])
            else:
                # Insert new sales record
                sales_entry = SalesData(
                    medicine_id=medicine.medicine_id,
                    quantity_sold=int(row['Total_Quantity']),
                    week_identifier=week_identifier,
                    year=int(row['Year']),
                    week_number=int(row['Week_Number'])
                )
                db.add(sales_entry)
                sales_inserted += 1
            
            # Update stock (reduce by quantity sold)
            stock = db.query(Stock).filter(
                Stock.medicine_id == medicine.medicine_id
            ).first()
            
            if stock:
                stock.current_stock = max(0, stock.current_stock - int(row['Total_Quantity']))
                stocks_updated += 1
            else:
                # Create stock entry if doesn't exist
                new_stock = Stock(
                    medicine_id=medicine.medicine_id,
                    current_stock=0
                )
                db.add(new_stock)
                stocks_updated += 1
        
        db.commit()
        
        # ✅ STEP 3: Generate predictions
        prediction_service = PredictionService()
        predictions = prediction_service.generate_predictions(df, db)
        
        # ✅ STEP 4: Generate alerts (NEW!)
        alert_service = AlertService()
        alerts_result = alert_service.generate_all_alerts(db)
        
        return {
            "success": True,
            "message": "Sales data uploaded and processed successfully",
            "summary": {
                "sales_inserted": sales_inserted,
                "stocks_updated": stocks_updated,
                "predictions_generated": len(predictions),
                "low_stock_alerts_created": alerts_result['low_stock_alerts'],  # ✅ NEW
                "expiry_alerts_created": alerts_result['expiry_alerts'],        # ✅ NEW
                "total_alerts_created": alerts_result['total_alerts'],          # ✅ NEW
                "skipped_products": skipped
            }
        }
        
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")


@router.post("/", response_model=SalesDataResponse)
async def create_sales_record(
    sales_data: SalesDataCreate,
    db: Session = Depends(get_db)
):
    """Create a single sales record manually"""
    
    # Verify medicine exists
    medicine = db.query(Medicine).filter(
        Medicine.medicine_id == sales_data.medicine_id
    ).first()
    
    if not medicine:
        raise HTTPException(status_code=404, detail="Medicine not found")
    
    # Create week identifier
    week_identifier = f"{sales_data.year}-W{sales_data.week_number:02d}"
    
    # Create sales record
    new_sales = SalesData(
        medicine_id=sales_data.medicine_id,
        quantity_sold=sales_data.quantity_sold,
        week_identifier=week_identifier,
        year=sales_data.year,
        week_number=sales_data.week_number
    )
    
    db.add(new_sales)
    
    # Update stock
    stock = db.query(Stock).filter(
        Stock.medicine_id == sales_data.medicine_id
    ).first()
    
    if stock:
        stock.current_stock = max(0, stock.current_stock - sales_data.quantity_sold)
    
    db.commit()
    db.refresh(new_sales)
    
    return new_sales


# ==================== READ ====================
@router.get("/", response_model=List[SalesDataResponse])
async def get_all_sales(
    db: Session = Depends(get_db),
    medicine_id: Optional[int] = Query(None, description="Filter by medicine ID"),
    year: Optional[int] = Query(None, description="Filter by year"),
    limit: int = Query(100, le=1000, description="Limit results")
):
    """Get all sales records with optional filters"""
    
    query = db.query(SalesData)
    
    if medicine_id:
        query = query.filter(SalesData.medicine_id == medicine_id)
    
    if year:
        query = query.filter(SalesData.year == year)
    
    sales = query.order_by(
        desc(SalesData.year), 
        desc(SalesData.week_number)
    ).limit(limit).all()
    
    return sales


@router.get("/{sales_id}", response_model=SalesDataResponse)
async def get_sales_by_id(sales_id: int, db: Session = Depends(get_db)):
    """Get a specific sales record by ID"""
    
    sales = db.query(SalesData).filter(SalesData.sales_id == sales_id).first()
    
    if not sales:
        raise HTTPException(status_code=404, detail="Sales record not found")
    
    return sales


@router.get("/medicine/{medicine_id}")
async def get_sales_history_by_medicine(
    medicine_id: int,
    db: Session = Depends(get_db)
):
    """Get sales history for a specific medicine"""
    
    medicine = db.query(Medicine).filter(
        Medicine.medicine_id == medicine_id
    ).first()
    
    if not medicine:
        raise HTTPException(status_code=404, detail="Medicine not found")
    
    sales = db.query(SalesData).filter(
        SalesData.medicine_id == medicine_id
    ).order_by(desc(SalesData.year), desc(SalesData.week_number)).all()
    
    return {
        "medicine_name": medicine.medicine_name,
        "medicine_id": medicine_id,
        "total_records": len(sales),
        "sales_history": sales
    }


# ==================== UPDATE ====================
@router.put("/{sales_id}", response_model=SalesDataResponse)
async def update_sales_record(
    sales_id: int,
    quantity_sold: int = Query(..., gt=0),
    db: Session = Depends(get_db)
):
    """Update quantity sold in a sales record"""
    
    sales = db.query(SalesData).filter(SalesData.sales_id == sales_id).first()
    
    if not sales:
        raise HTTPException(status_code=404, detail="Sales record not found")
    
    # Calculate difference to adjust stock
    old_quantity = sales.quantity_sold
    difference = quantity_sold - old_quantity
    
    # Update sales record
    sales.quantity_sold = quantity_sold
    
    # Adjust stock accordingly
    stock = db.query(Stock).filter(
        Stock.medicine_id == sales.medicine_id
    ).first()
    
    if stock:
        stock.current_stock = max(0, stock.current_stock - difference)
    
    db.commit()
    db.refresh(sales)
    
    return sales


# ==================== DELETE ====================
@router.delete("/{sales_id}")
async def delete_sales_record(sales_id: int, db: Session = Depends(get_db)):
    """Delete a sales record"""
    
    sales = db.query(SalesData).filter(SalesData.sales_id == sales_id).first()
    
    if not sales:
        raise HTTPException(status_code=404, detail="Sales record not found")
    
    # Restore stock (add back the quantity)
    stock = db.query(Stock).filter(
        Stock.medicine_id == sales.medicine_id
    ).first()
    
    if stock:
        stock.current_stock += sales.quantity_sold
    
    db.delete(sales)
    db.commit()
    
    return {"message": "Sales record deleted successfully", "sales_id": sales_id}
