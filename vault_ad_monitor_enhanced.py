#!/usr/bin/env python3
"""
Enhanced Vault AD Bind Account Monitor with ML Feature Collection
Builds on existing monitoring to collect richer data for predictive ML
"""

import requests
import json
import time
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional
import statistics
from collections import deque
import os

# Configuration
VAULT_CLUSTERS = [
    {
        "name": "prod-vault-primary",
        "url": "https://vault-primary.example.com:8200",
        "token": os.getenv("VAULT_PRIMARY_TOKEN"),
        "ad_mount": "ad"
    },
    {
        "name": "prod-vault-dr",
        "url": "https://vault-dr.example.com:8200",
        "token": os.getenv("VAULT_DR_TOKEN"),
        "ad_mount": "ad"
    }
]

SPLUNK_HEC_URL = os.getenv("SPLUNK_HEC_URL", "https://splunk.example.com:8088/services/collector")
SPLUNK_HEC_TOKEN = os.getenv("SPLUNK_HEC_TOKEN")
SPLUNK_INDEX = "vault_ad_monitoring"

# Historical window for feature calculation
HISTORY_WINDOW_SIZE = 100  # Keep last 100 measurements per cluster

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class ADBindHealthMonitor:
    """Enhanced AD Bind Account Health Monitor with ML features"""
    
    def __init__(self):
        self.history = {}  # Store historical metrics per cluster
        self.baseline_metrics = {}  # Store baseline healthy metrics
        
    def get_ad_config(self, vault_url: str, token: str, mount: str) -> Optional[Dict]:
        """Fetch AD configuration from Vault"""
        try:
            headers = {"X-Vault-Token": token}
            response = requests.get(
                f"{vault_url}/v1/auth/{mount}/config",
                headers=headers,
                verify=True,
                timeout=10
            )
            response.raise_for_status()
            return response.json().get("data", {})
        except Exception as e:
            logger.error(f"Failed to get AD config: {e}")
            return None
    
    def test_ad_bind(self, vault_url: str, token: str, mount: str) -> Dict:
        """
        Test AD bind account connectivity
        Returns timing and success metrics
        """
        start_time = time.time()
        
        try:
            headers = {"X-Vault-Token": token}
            
            # Test bind by querying groups (lightweight operation)
            response = requests.get(
                f"{vault_url}/v1/auth/{mount}/groups",
                headers=headers,
                verify=True,
                timeout=15
            )
            
            elapsed_time = time.time() - start_time
            
            if response.status_code == 200:
                return {
                    "success": True,
                    "response_time": elapsed_time,
                    "status_code": 200,
                    "error": None
                }
            else:
                return {
                    "success": False,
                    "response_time": elapsed_time,
                    "status_code": response.status_code,
                    "error": f"HTTP {response.status_code}"
                }
                
        except requests.exceptions.Timeout:
            elapsed_time = time.time() - start_time
            return {
                "success": False,
                "response_time": elapsed_time,
                "status_code": 0,
                "error": "Timeout"
            }
        except Exception as e:
            elapsed_time = time.time() - start_time
            return {
                "success": False,
                "response_time": elapsed_time,
                "status_code": 0,
                "error": str(e)
            }
    
    def calculate_features(self, cluster_name: str, current_metric: Dict) -> Dict:
        """
        Calculate ML features from current and historical metrics
        These features will be used for prediction
        """
        # Initialize history for this cluster if needed
        if cluster_name not in self.history:
            self.history[cluster_name] = deque(maxlen=HISTORY_WINDOW_SIZE)
        
        history = self.history[cluster_name]
        history.append(current_metric)
        
        features = {
            "cluster": cluster_name,
            "timestamp": datetime.utcnow().isoformat(),
            
            # Current state
            "current_success": int(current_metric["success"]),
            "current_response_time": current_metric["response_time"],
            "current_status_code": current_metric.get("status_code", 0),
            
            # Historical features (if we have enough history)
            "metrics_available": len(history)
        }
        
        if len(history) >= 5:
            # Response time features
            recent_times = [m["response_time"] for m in list(history)[-20:]]
            features.update({
                "response_time_mean_20": statistics.mean(recent_times),
                "response_time_std_20": statistics.stdev(recent_times) if len(recent_times) > 1 else 0,
                "response_time_max_20": max(recent_times),
                "response_time_min_20": min(recent_times),
            })
            
            # Success rate features
            recent_success = [int(m["success"]) for m in list(history)[-20:]]
            features.update({
                "success_rate_20": sum(recent_success) / len(recent_success),
                "failures_last_20": recent_success.count(0),
            })
            
            # Trend detection (comparing recent vs older)
            if len(history) >= 40:
                older_times = [m["response_time"] for m in list(history)[-40:-20]]
                features.update({
                    "response_time_mean_old_20": statistics.mean(older_times),
                    "response_time_trend": features["response_time_mean_20"] - statistics.mean(older_times),
                })
                
                older_success = [int(m["success"]) for m in list(history)[-40:-20]]
                features.update({
                    "success_rate_old_20": sum(older_success) / len(older_success),
                    "success_rate_trend": features["success_rate_20"] - (sum(older_success) / len(older_success)),
                })
        
        # Calculate rate of change (velocity)
        if len(history) >= 3:
            last_3_times = [m["response_time"] for m in list(history)[-3:]]
            features["response_time_velocity"] = (last_3_times[-1] - last_3_times[0]) / 2
        
        # Consecutive failure count
        consecutive_failures = 0
        for metric in reversed(list(history)):
            if not metric["success"]:
                consecutive_failures += 1
            else:
                break
        features["consecutive_failures"] = consecutive_failures
        
        # Time since last failure
        time_since_failure = None
        for i, metric in enumerate(reversed(list(history))):
            if not metric["success"]:
                time_since_failure = i
                break
        features["checks_since_last_failure"] = time_since_failure if time_since_failure is not None else len(history)
        
        return features
    
    def check_cluster(self, cluster: Dict) -> Dict:
        """
        Check a single Vault cluster and calculate all features
        """
        logger.info(f"Checking cluster: {cluster['name']}")
        
        # Get AD configuration
        ad_config = self.get_ad_config(
            cluster["url"],
            cluster["token"],
            cluster["ad_mount"]
        )
        
        # Test bind
        bind_result = self.test_ad_bind(
            cluster["url"],
            cluster["token"],
            cluster["ad_mount"]
        )
        
        # Calculate features
        features = self.calculate_features(cluster["name"], bind_result)
        
        # Combine all data for this check
        check_data = {
            **features,
            "ad_config": {
                "url": ad_config.get("url") if ad_config else None,
                "binddn": ad_config.get("binddn") if ad_config else None,
                "userdn": ad_config.get("userdn") if ad_config else None,
            } if ad_config else None,
            "vault_url": cluster["url"],
            "mount_path": cluster["ad_mount"],
        }
        
        return check_data
    
    def send_to_splunk(self, data: Dict, sourcetype: str = "vault:ad:health"):
        """Send data to Splunk HEC"""
        if not SPLUNK_HEC_TOKEN:
            logger.warning("Splunk HEC token not configured, skipping send")
            return
        
        try:
            headers = {
                "Authorization": f"Splunk {SPLUNK_HEC_TOKEN}",
                "Content-Type": "application/json"
            }
            
            payload = {
                "time": time.time(),
                "index": SPLUNK_INDEX,
                "sourcetype": sourcetype,
                "event": data
            }
            
            response = requests.post(
                SPLUNK_HEC_URL,
                headers=headers,
                json=payload,
                verify=True,
                timeout=10
            )
            response.raise_for_status()
            logger.info(f"Sent data to Splunk for cluster {data.get('cluster')}")
            
        except Exception as e:
            logger.error(f"Failed to send to Splunk: {e}")
    
    def run_monitoring_cycle(self):
        """Run one complete monitoring cycle across all clusters"""
        logger.info("Starting monitoring cycle")
        
        for cluster in VAULT_CLUSTERS:
            try:
                check_data = self.check_cluster(cluster)
                self.send_to_splunk(check_data)
                
                # Log critical issues immediately
                if not check_data["current_success"]:
                    logger.error(f"CRITICAL: AD bind failure on {cluster['name']}: {check_data.get('error')}")
                elif check_data.get("consecutive_failures", 0) > 0:
                    logger.warning(f"WARNING: Recent failures detected on {cluster['name']}")
                elif check_data.get("response_time_mean_20", 0) > 5.0:
                    logger.warning(f"WARNING: Slow response times on {cluster['name']}: {check_data['response_time_mean_20']:.2f}s")
                
            except Exception as e:
                logger.error(f"Error checking cluster {cluster['name']}: {e}")
        
        logger.info("Monitoring cycle complete")
    
    def run_continuous(self, interval_seconds: int = 300):
        """Run monitoring continuously"""
        logger.info(f"Starting continuous monitoring (interval: {interval_seconds}s)")
        
        while True:
            try:
                self.run_monitoring_cycle()
                time.sleep(interval_seconds)
            except KeyboardInterrupt:
                logger.info("Monitoring stopped by user")
                break
            except Exception as e:
                logger.error(f"Error in monitoring loop: {e}")
                time.sleep(60)  # Wait before retrying


def main():
    """Main entry point"""
    monitor = ADBindHealthMonitor()
    
    # Run continuous monitoring (5 minute intervals)
    monitor.run_continuous(interval_seconds=300)


if __name__ == "__main__":
    main()
