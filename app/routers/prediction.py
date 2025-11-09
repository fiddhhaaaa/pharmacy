from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import File, UploadFile
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, and_
from typing import List, Optional
from app.database import get_db
from app.models import Medicine, SalesData, Stock, Prediction
from app.schemas import PredictionResponse
from app.services.prediction import PredictionService

router = APIRouter(prefix="/api/predictions", tags=["Predictions"])


@router.get("/upload", response_model=List[PredictionResponse])
async def get_predicted_demand(
    db: Session = Depends(get_db),
    medicine_id: Optional[int] = Query(None, description="Filter by medicine ID"),
    latest_only: bool = Query(True, description="Get only latest predictions")
):
    """
    Get predicted demand values for medicines
    """
    
    query = db.query(Prediction)
    
    if medicine_id:
        query = query.filter(Prediction.medicine_id == medicine_id)
    
    if latest_only:
        # Get only the latest prediction for each medicine
        latest = db.query(
            Prediction.medicine_id,
            func.max(Prediction.prediction_date).label('max_date')
        ).group_by(Prediction.medicine_id).subquery()
        
        query = query.join(
            latest,
            and_(
                Prediction.medicine_id == latest.c.medicine_id,
                Prediction.prediction_date == latest.c.max_date
            )
        )
    
    predictions = query.order_by(desc(Prediction.prediction_date)).all()
    
    return predictions

@router.post("/upload")
async def upload_csv(file: UploadFile = File(...), db: Session = Depends(get_db)):
    import pandas as pd
    

    if not file.filename.endswith(".csv"):
        return {"error": "Invalid file type"}

    contents = await file.read()
    from io import StringIO
    df = pd.read_csv(StringIO(contents.decode("utf-8")))

    service = PredictionService()
    predictions = service.generate_predictions(df, db)

    return {"predictions": predictions}


@router.get("/summary", tags=["Predictions"])
async def get_prediction_summary_dashboard(
    db: Session = Depends(get_db)
):
    """
    Get the latest predictions for all medicines (for dashboard display):
    - Medicine name
    - Predicted demand
    - Reorder level
    - Current stock
    """

    # Get the latest prediction per medicine
    latest_predictions = db.query(
        Prediction.medicine_id,
        func.max(Prediction.prediction_date).label("max_date")
    ).group_by(Prediction.medicine_id).subquery()

    # Join with Medicine and Stock to get full details
    query = db.query(
        Medicine.medicine_name,
        Prediction.predicted_demand,
        Prediction.reorder_level,
        Stock.current_stock,
        Prediction.prediction_date
    ).join(
        Prediction, Medicine.medicine_id == Prediction.medicine_id
    ).outerjoin(
        Stock, Medicine.medicine_id == Stock.medicine_id
    ).join(
        latest_predictions,
        and_(
            Prediction.medicine_id == latest_predictions.c.medicine_id,
            Prediction.prediction_date == latest_predictions.c.max_date
        )
    ).order_by(Medicine.medicine_name)

    results = query.all()

    # Prepare for dashboard
    dashboard_list = []
    for med_name, pred_demand, reorder, curr_stock, pred_date in results:
        current = curr_stock if curr_stock else 0
        status = (
            "Out of Stock" if current == 0 else
            "Low Stock" if current <= reorder else
            "Adequate"
        )

        dashboard_list.append({
            "medicine_name": med_name,
            "predicted_demand": pred_demand,
            "reorder_level": reorder,
            "current_stock": current,
            "stock_status": status,
            "prediction_date": pred_date
        })

    return {
        "total_medicines": len(dashboard_list),
        "predictions": dashboard_list
    }



@router.get("/{medicine_id}")
async def get_prediction_by_medicine(medicine_id: int, db: Session = Depends(get_db)):
    """Get latest prediction for a specific medicine"""
    
    prediction = db.query(Prediction).filter(
        Prediction.medicine_id == medicine_id
    ).order_by(desc(Prediction.prediction_date)).first()
    
    if not prediction:
        raise HTTPException(status_code=404, detail="No prediction found for this medicine")
    
    medicine = db.query(Medicine).filter(
        Medicine.medicine_id == medicine_id
    ).first()
    
    return {
        "medicine_name": medicine.medicine_name,
        "prediction": prediction
    }