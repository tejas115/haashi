#!/usr/bin/env python3
"""
ML Prediction Service for Vault AD Bind Account Failures
Trains models and makes real-time predictions
"""

import requests
import json
import logging
import pickle
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier, GradientBoostingRegressor, IsolationForest
from sklearn.model_selection import train_test_split, cross_val_score
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import classification_report, confusion_matrix, mean_absolute_error
import joblib

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
SPLUNK_URL = os.getenv("SPLUNK_URL", "https://splunk.example.com:8089")
SPLUNK_TOKEN = os.getenv("SPLUNK_TOKEN")
SPLUNK_INDEX = "vault_ad_monitoring"
SPLUNK_HEC_URL = os.getenv("SPLUNK_HEC_URL", "https://splunk.example.com:8088/services/collector")
SPLUNK_HEC_TOKEN = os.getenv("SPLUNK_HEC_TOKEN")

MODEL_DIR = "/home/claude/models"
os.makedirs(MODEL_DIR, exist_ok=True)


class VaultADPredictionService:
    """ML Service for predicting AD bind failures"""
    
    def __init__(self):
        self.failure_predictor = None  # Random Forest for binary classification
        self.time_to_failure = None    # Gradient Boosting for time prediction
        self.anomaly_detector = None   # Isolation Forest for anomalies
        self.scaler = None             # Feature scaler
        
        self.feature_columns = [
            "current_response_time",
            "response_time_mean_20",
            "response_time_std_20",
            "response_time_max_20",
            "response_time_trend",
            "response_time_velocity",
            "success_rate_20",
            "success_rate_trend",
            "failures_last_20",
            "consecutive_failures",
            "checks_since_last_failure",
        ]
    
    def fetch_training_data_from_splunk(
        self, 
        days_back: int = 30,
        cluster: Optional[str] = None
    ) -> pd.DataFrame:
        """
        Fetch historical data from Splunk for training
        
        SPL Query:
        index=vault_ad_monitoring sourcetype="vault:ad:health"
        | table _time cluster current_success current_response_time response_time_mean_20 ...
        """
        logger.info(f"Fetching training data from Splunk (last {days_back} days)")
        
        # Build Splunk search query
        earliest_time = f"-{days_back}d"
        search_query = f'''
        search index={SPLUNK_INDEX} sourcetype="vault:ad:health"
        {f'cluster="{cluster}"' if cluster else ''}
        | table _time cluster current_success current_response_time 
                response_time_mean_20 response_time_std_20 response_time_max_20 
                response_time_min_20 response_time_trend response_time_velocity
                success_rate_20 success_rate_trend failures_last_20 
                consecutive_failures checks_since_last_failure
        | sort 0 _time
        '''
        
        try:
            headers = {
                "Authorization": f"Bearer {SPLUNK_TOKEN}",
                "Content-Type": "application/x-www-form-urlencoded"
            }
            
            data = {
                "search": search_query,
                "earliest_time": earliest_time,
                "output_mode": "json",
                "max_count": 50000
            }
            
            response = requests.post(
                f"{SPLUNK_URL}/services/search/jobs/export",
                headers=headers,
                data=data,
                verify=True,
                timeout=300
            )
            response.raise_for_status()
            
            # Parse JSONL response
            results = []
            for line in response.text.strip().split('\n'):
                if line:
                    result = json.loads(line)
                    results.append(result.get('result', {}))
            
            df = pd.DataFrame(results)
            logger.info(f"Fetched {len(df)} records from Splunk")
            
            return df
            
        except Exception as e:
            logger.error(f"Failed to fetch from Splunk: {e}")
            # Return empty dataframe with expected columns
            return pd.DataFrame(columns=self.feature_columns + ["current_success"])
    
    def prepare_training_data(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.Series]:
        """
        Prepare data for training by creating labels and cleaning features
        
        Label strategy:
        - failure_within_24h: 1 if any failure occurs in next 48 checks (~24 hours at 30min intervals)
        """
        logger.info("Preparing training data")
        
        if len(df) < 100:
            logger.warning("Insufficient data for training (need at least 100 samples)")
            return None, None
        
        # Convert columns to numeric
        for col in self.feature_columns:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        df['current_success'] = pd.to_numeric(df['current_success'], errors='coerce')
        
        # Drop rows with missing critical features
        df = df.dropna(subset=['current_success', 'current_response_time'])
        
        # Create target label: will there be a failure in next 24 hours?
        # Look ahead 48 checks (24 hours at 30min intervals = 48 checks)
        df = df.sort_values('_time')
        df['failure_within_24h'] = 0
        
        for idx in range(len(df) - 48):
            # Check if any failure in next 48 checks
            next_48 = df.iloc[idx+1:idx+49]['current_success']
            if (next_48 == 0).any():
                df.at[df.index[idx], 'failure_within_24h'] = 1
        
        # Remove last 48 rows (no future data to label)
        df = df.iloc[:-48]
        
        # Prepare features and labels
        X = df[self.feature_columns].fillna(0)
        y = df['failure_within_24h']
        
        logger.info(f"Training data prepared: {len(X)} samples, {y.sum()} positive cases ({y.mean()*100:.1f}%)")
        
        return X, y
    
    def train_failure_predictor(self, X: pd.DataFrame, y: pd.Series):
        """Train Random Forest classifier to predict failures"""
        logger.info("Training failure prediction model")
        
        # Split data
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, stratify=y
        )
        
        # Scale features
        self.scaler = StandardScaler()
        X_train_scaled = self.scaler.fit_transform(X_train)
        X_test_scaled = self.scaler.transform(X_test)
        
        # Train Random Forest with class balancing
        self.failure_predictor = RandomForestClassifier(
            n_estimators=200,
            max_depth=10,
            min_samples_split=10,
            min_samples_leaf=5,
            class_weight='balanced',  # Handle imbalanced data
            random_state=42,
            n_jobs=-1
        )
        
        self.failure_predictor.fit(X_train_scaled, y_train)
        
        # Evaluate
        y_pred = self.failure_predictor.predict(X_test_scaled)
        y_pred_proba = self.failure_predictor.predict_proba(X_test_scaled)[:, 1]
        
        logger.info("\n=== Failure Predictor Performance ===")
        logger.info(f"\n{classification_report(y_test, y_pred)}")
        logger.info(f"\nConfusion Matrix:\n{confusion_matrix(y_test, y_pred)}")
        
        # Feature importance
        importance_df = pd.DataFrame({
            'feature': self.feature_columns,
            'importance': self.failure_predictor.feature_importances_
        }).sort_values('importance', ascending=False)
        
        logger.info("\n=== Feature Importance ===")
        logger.info(f"\n{importance_df.to_string()}")
        
        # Cross-validation score
        cv_scores = cross_val_score(
            self.failure_predictor, X_train_scaled, y_train, cv=5, scoring='f1'
        )
        logger.info(f"\nCross-validation F1 scores: {cv_scores}")
        logger.info(f"Mean CV F1: {cv_scores.mean():.3f} (+/- {cv_scores.std():.3f})")
        
        return {
            "test_accuracy": (y_pred == y_test).mean(),
            "feature_importance": importance_df.to_dict('records'),
            "cv_f1_mean": cv_scores.mean(),
            "cv_f1_std": cv_scores.std()
        }
    
    def train_anomaly_detector(self, X: pd.DataFrame):
        """Train Isolation Forest for anomaly detection"""
        logger.info("Training anomaly detection model")
        
        X_scaled = self.scaler.transform(X)
        
        self.anomaly_detector = IsolationForest(
            n_estimators=100,
            contamination=0.05,  # Expect 5% anomalies
            random_state=42,
            n_jobs=-1
        )
        
        self.anomaly_detector.fit(X_scaled)
        
        # Evaluate on training data
        anomaly_scores = self.anomaly_detector.score_samples(X_scaled)
        predictions = self.anomaly_detector.predict(X_scaled)
        
        anomaly_rate = (predictions == -1).sum() / len(predictions)
        logger.info(f"Anomaly detection trained: {anomaly_rate*100:.1f}% flagged as anomalies")
        
        return {"anomaly_rate": anomaly_rate}
    
    def train_all_models(self, days_back: int = 30):
        """Train all ML models"""
        logger.info("=== Starting model training ===")
        
        # Fetch data
        df = self.fetch_training_data_from_splunk(days_back=days_back)
        
        if len(df) < 100:
            logger.error("Insufficient data for training")
            return None
        
        # Prepare data
        X, y = self.prepare_training_data(df)
        
        if X is None:
            logger.error("Failed to prepare training data")
            return None
        
        # Train models
        results = {}
        
        # 1. Failure predictor
        results['failure_predictor'] = self.train_failure_predictor(X, y)
        
        # 2. Anomaly detector
        results['anomaly_detector'] = self.train_anomaly_detector(X)
        
        # Save models
        self.save_models()
        
        logger.info("=== Model training complete ===")
        
        return results
    
    def save_models(self):
        """Save trained models to disk"""
        logger.info(f"Saving models to {MODEL_DIR}")
        
        joblib.dump(self.failure_predictor, f"{MODEL_DIR}/failure_predictor.pkl")
        joblib.dump(self.anomaly_detector, f"{MODEL_DIR}/anomaly_detector.pkl")
        joblib.dump(self.scaler, f"{MODEL_DIR}/scaler.pkl")
        
        # Save metadata
        metadata = {
            "trained_at": datetime.utcnow().isoformat(),
            "feature_columns": self.feature_columns,
            "model_versions": {
                "failure_predictor": "RandomForest-v1",
                "anomaly_detector": "IsolationForest-v1"
            }
        }
        
        with open(f"{MODEL_DIR}/metadata.json", 'w') as f:
            json.dump(metadata, f, indent=2)
        
        logger.info("Models saved successfully")
    
    def load_models(self):
        """Load trained models from disk"""
        logger.info(f"Loading models from {MODEL_DIR}")
        
        try:
            self.failure_predictor = joblib.load(f"{MODEL_DIR}/failure_predictor.pkl")
            self.anomaly_detector = joblib.load(f"{MODEL_DIR}/anomaly_detector.pkl")
            self.scaler = joblib.load(f"{MODEL_DIR}/scaler.pkl")
            
            with open(f"{MODEL_DIR}/metadata.json", 'r') as f:
                metadata = json.load(f)
            
            logger.info(f"Models loaded (trained at: {metadata['trained_at']})")
            return True
            
        except Exception as e:
            logger.error(f"Failed to load models: {e}")
            return False
    
    def predict(self, features: Dict) -> Dict:
        """
        Make predictions on current features
        Returns risk assessment and recommendations
        """
        if not self.failure_predictor or not self.scaler:
            logger.error("Models not loaded")
            return {"error": "Models not loaded"}
        
        # Prepare features
        feature_values = [features.get(col, 0) for col in self.feature_columns]
        X = np.array([feature_values])
        X_scaled = self.scaler.transform(X)
        
        # Predict failure probability
        failure_prob = self.failure_predictor.predict_proba(X_scaled)[0, 1]
        failure_pred = self.failure_predictor.predict(X_scaled)[0]
        
        # Detect anomaly
        anomaly_score = self.anomaly_detector.score_samples(X_scaled)[0]
        is_anomaly = self.anomaly_detector.predict(X_scaled)[0] == -1
        
        # Calculate risk score (0-100)
        risk_score = int(failure_prob * 100)
        
        # Determine severity
        if risk_score >= 80 or features.get("consecutive_failures", 0) >= 3:
            severity = "CRITICAL"
        elif risk_score >= 50 or is_anomaly:
            severity = "HIGH"
        elif risk_score >= 30:
            severity = "MEDIUM"
        else:
            severity = "LOW"
        
        # Generate recommendations
        recommendations = []
        if risk_score >= 50:
            recommendations.append("Schedule proactive credential rotation within 24 hours")
        if features.get("response_time_trend", 0) > 1.0:
            recommendations.append("Investigate increasing response times - possible network or AD server issues")
        if features.get("consecutive_failures", 0) >= 2:
            recommendations.append("URGENT: Multiple consecutive failures detected - rotate credentials immediately")
        if is_anomaly:
            recommendations.append("Unusual pattern detected - review recent changes to Vault or AD configuration")
        
        prediction = {
            "timestamp": datetime.utcnow().isoformat(),
            "cluster": features.get("cluster"),
            "risk_score": risk_score,
            "severity": severity,
            "failure_probability": round(failure_prob, 3),
            "will_fail_24h": bool(failure_pred),
            "is_anomaly": is_anomaly,
            "anomaly_score": round(anomaly_score, 3),
            "recommendations": recommendations,
            "features_analyzed": {
                "response_time_mean": features.get("response_time_mean_20"),
                "response_time_trend": features.get("response_time_trend"),
                "success_rate": features.get("success_rate_20"),
                "consecutive_failures": features.get("consecutive_failures")
            }
        }
        
        return prediction
    
    def send_prediction_to_splunk(self, prediction: Dict):
        """Send prediction results to Splunk"""
        if not SPLUNK_HEC_TOKEN:
            logger.warning("Splunk HEC token not configured")
            return
        
        try:
            headers = {
                "Authorization": f"Splunk {SPLUNK_HEC_TOKEN}",
                "Content-Type": "application/json"
            }
            
            payload = {
                "time": datetime.utcnow().timestamp(),
                "index": SPLUNK_INDEX,
                "sourcetype": "vault:ad:prediction",
                "event": prediction
            }
            
            response = requests.post(
                SPLUNK_HEC_URL,
                headers=headers,
                json=payload,
                verify=True,
                timeout=10
            )
            response.raise_for_status()
            
            logger.info(f"Sent prediction to Splunk: risk_score={prediction['risk_score']}, severity={prediction['severity']}")
            
        except Exception as e:
            logger.error(f"Failed to send prediction to Splunk: {e}")


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description="Vault AD Prediction Service")
    parser.add_argument("--train", action="store_true", help="Train models")
    parser.add_argument("--days", type=int, default=30, help="Days of historical data for training")
    parser.add_argument("--predict", action="store_true", help="Run prediction on latest data")
    
    args = parser.parse_args()
    
    service = VaultADPredictionService()
    
    if args.train:
        # Train models
        results = service.train_all_models(days_back=args.days)
        if results:
            logger.info("Training completed successfully")
            logger.info(json.dumps(results, indent=2))
    
    elif args.predict:
        # Load models and make predictions
        if not service.load_models():
            logger.error("Failed to load models. Train first with --train")
            return
        
        # Fetch latest data from Splunk
        df = service.fetch_training_data_from_splunk(days_back=1)
        
        if len(df) > 0:
            # Get latest features per cluster
            for cluster in df['cluster'].unique():
                cluster_df = df[df['cluster'] == cluster].sort_values('_time')
                latest = cluster_df.iloc[-1].to_dict()
                
                prediction = service.predict(latest)
                service.send_prediction_to_splunk(prediction)
                
                logger.info(f"\n=== Prediction for {cluster} ===")
                logger.info(json.dumps(prediction, indent=2))
    
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
