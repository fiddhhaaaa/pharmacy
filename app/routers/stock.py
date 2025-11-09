from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
from app.database import get_db
from app.models import Stock, Medicine
from app.schemas import (
    StockResponse, 
    StockUpdate, 
    StockAdjustment
)

router = APIRouter(prefix="/api/stock", tags=["stock"])


@router.get("/", response_model=List[StockResponse])
async def get_all_stock(
    db: Session = Depends(get_db),
    medicine_name: Optional[str] = Query(None, description="Filter by medicine name"),
    low_stock_only: bool = Query(False, description="Show only low stock items")
):
    """Get all stock records with optional filters"""
    
    query = db.query(Stock).join(Medicine)
    
    if medicine_name:
        query = query.filter(Medicine.medicine_name.ilike(f"%{medicine_name}%"))
    
    if low_stock_only:
        # Show items where current stock <= reorder level
        query = query.filter(Stock.current_stock <= Medicine.safety_stock)
    
    stocks = query.all()
    return stocks


@router.get("/{medicine_id}", response_model=StockResponse)
async def get_stock_by_medicine(medicine_id: int, db: Session = Depends(get_db)):
    """Get stock for a specific medicine"""
    
    stock = db.query(Stock).filter(Stock.medicine_id == medicine_id).first()
    
    if not stock:
        raise HTTPException(status_code=404, detail="Stock record not found")
    
    return stock


@router.put("/{medicine_id}", response_model=StockResponse)
async def update_stock(
    medicine_id: int,
    stock_update: StockUpdate,
    db: Session = Depends(get_db)
):
    """Update stock level directly (for manual corrections)"""
    
    stock = db.query(Stock).filter(Stock.medicine_id == medicine_id).first()
    
    if not stock:
        raise HTTPException(status_code=404, detail="Stock record not found")
    
    stock.current_stock = stock_update.current_stock
    db.commit()
    db.refresh(stock)
    
    return stock


@router.post("/{medicine_id}/adjust", response_model=StockResponse)
async def adjust_stock(
    medicine_id: int,
    adjustment: StockAdjustment,
    db: Session = Depends(get_db)
):
    """
    Adjust stock by adding or subtracting quantity
    Positive adjustment = stock received
    Negative adjustment = stock removed/damaged
    """
    
    stock = db.query(Stock).filter(Stock.medicine_id == medicine_id).first()
    
    if not stock:
        raise HTTPException(status_code=404, detail="Stock record not found")
    
    new_stock = stock.current_stock + adjustment.adjustment
    
    if new_stock < 0:
        raise HTTPException(
            status_code=400, 
            detail="Adjustment would result in negative stock"
        )
    
    stock.current_stock = new_stock
    db.commit()
    db.refresh(stock)
    
    # Log the adjustment reason (you can add an audit log table for this)
    print(f"Stock adjusted for medicine {medicine_id}: {adjustment.reason}")
    
    return stock


@router.post("/replenish/{medicine_id}", response_model=StockResponse)
async def replenish_stock(
    medicine_id: int,
    quantity: int = Query(..., gt=0, description="Quantity to add"),
    db: Session = Depends(get_db)
):
    """Replenish stock (add new stock received)"""
    
    stock = db.query(Stock).filter(Stock.medicine_id == medicine_id).first()
    
    if not stock:
        raise HTTPException(status_code=404, detail="Stock record not found")
    
    stock.current_stock += quantity
    db.commit()
    db.refresh(stock)
    
    return stock


@router.get("/low-stock/alert")
async def get_low_stock_alerts(db: Session = Depends(get_db)):
    """Get all medicines with stock below reorder level"""
    
    from sqlalchemy import and_
    from app.models import Prediction
    from sqlalchemy import func
    
    # Get latest predictions
    latest_predictions = db.query(
        Prediction.medicine_id,
        func.max(Prediction.prediction_date).label('max_date')
    ).group_by(Prediction.medicine_id).subquery()
    
    low_stock_items = db.query(
        Medicine.medicine_id,
        Medicine.medicine_name,
        Stock.current_stock,
        Medicine.safety_stock,
        Prediction.reorder_level,
        Prediction.predicted_demand
    ).join(
        Stock, Medicine.medicine_id == Stock.medicine_id
    ).outerjoin(
        Prediction, Medicine.medicine_id == Prediction.medicine_id
    ).outerjoin(
        latest_predictions,
        and_(
            Prediction.medicine_id == latest_predictions.c.medicine_id,
            Prediction.prediction_date == latest_predictions.c.max_date
        )
    ).filter(
        Stock.current_stock <= Prediction.reorder_level
    ).all()
    
    alerts = []
    for item in low_stock_items:
        med_id, med_name, current, safety, reorder, demand = item
        
        status = "Critical" if current <= safety else "Low"
        shortage = reorder - current
        
        alerts.append({
            "medicine_id": med_id,
            "medicine_name": med_name,
            "current_stock": current,
            "reorder_level": reorder,
            "safety_stock": safety,
            "predicted_demand": demand,
            "shortage": shortage,
            "status": status,
            "recommended_order_quantity": max(shortage + demand, 0)
        })
    
    return {
        "total_alerts": len(alerts),
        "critical_count": len([a for a in alerts if a['status'] == 'Critical']),
        "low_count": len([a for a in alerts if a['status'] == 'Low']),
        "alerts": alerts
    }