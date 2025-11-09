from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone
from app.models import Alert, AlertType, Medicine, Stock, Prediction
from sqlalchemy import func, and_

class AlertService:
    
    @staticmethod
    def check_and_create_low_stock_alerts(db: Session):
        """
        Check all medicines and create low stock alerts
        where current_stock <= reorder_level
        """
        
        # Get latest predictions with reorder levels
        latest_predictions = db.query(
            Prediction.medicine_id,
            func.max(Prediction.prediction_date).label('max_date')
        ).group_by(Prediction.medicine_id).subquery()
        
        # Find medicines with low stock
        low_stock_medicines = db.query(
            Medicine.medicine_id,
            Medicine.medicine_name,
            Stock.current_stock,
            Prediction.reorder_level
        ).join(
            Stock, Medicine.medicine_id == Stock.medicine_id
        ).join(
            Prediction, Medicine.medicine_id == Prediction.medicine_id
        ).join(
            latest_predictions,
            and_(
                Prediction.medicine_id == latest_predictions.c.medicine_id,
                Prediction.prediction_date == latest_predictions.c.max_date
            )
        ).filter(
            Stock.current_stock <= Prediction.reorder_level
        ).all()
        
        alerts_created = 0
        
        for medicine_id, medicine_name, current_stock, reorder_level in low_stock_medicines:
            # Check if alert already exists for today
            existing_alert = db.query(Alert).filter(
                Alert.medicine_id == medicine_id,
                Alert.alert_type == AlertType.low_stock,
                func.date(Alert.alert_date) == datetime.now(timezone.utc).date()
            ).first()
            
            if not existing_alert:
                alert_message = f"Low stock alert: {medicine_name} (Current: {current_stock}, Reorder Level: {reorder_level})"
                
                new_alert = Alert(
                    medicine_id=medicine_id,
                    alert_type=AlertType.low_stock,
                    alert_message=alert_message
                )
                db.add(new_alert)
                alerts_created += 1
        
        db.commit()
        return alerts_created
    
    @staticmethod
    def check_and_create_expiry_alerts(db: Session, days_threshold: int = 30):
        """
        Check medicines expiring within the threshold (default 30 days)
        and create expiry alerts
        """
        
        today = datetime.now(timezone.utc).date()
        threshold_date = today + timedelta(days=days_threshold)
        
        # Find medicines expiring soon
        expiring_medicines = db.query(Medicine).filter(
            Medicine.expiry_date <= threshold_date,
            Medicine.expiry_date >= today
        ).all()
        
        alerts_created = 0
        
        for medicine in expiring_medicines:
            days_until_expiry = (medicine.expiry_date - today).days
            
            # Check if alert already exists for today
            existing_alert = db.query(Alert).filter(
                Alert.medicine_id == medicine.medicine_id,
                Alert.alert_type == AlertType.expiry,
                func.date(Alert.alert_date) == today
            ).first()
            
            if not existing_alert:
                alert_message = f"Expiry alert: {medicine.medicine_name} expires in {days_until_expiry} days (Expiry: {medicine.expiry_date})"
                
                new_alert = Alert(
                    medicine_id=medicine.medicine_id,
                    alert_type=AlertType.expiry,
                    alert_message=alert_message
                )
                db.add(new_alert)
                alerts_created += 1
        
        db.commit()
        return alerts_created
    
    @staticmethod
    def generate_all_alerts(db: Session):
        """Generate both low stock and expiry alerts"""
        
        low_stock_alerts = AlertService.check_and_create_low_stock_alerts(db)
        expiry_alerts = AlertService.check_and_create_expiry_alerts(db)
        
        return {
            "low_stock_alerts": low_stock_alerts,
            "expiry_alerts": expiry_alerts,
            "total_alerts": low_stock_alerts + expiry_alerts
        }