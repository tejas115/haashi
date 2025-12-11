# POC3: Predictive AD Bind Account Monitoring for HashiCorp Vault

## Executive Summary

This POC implements machine learning-based predictive monitoring for Vault AD bind account health, aiming to predict failures 24-48 hours before they occur. This enables proactive credential rotation and prevents customer-impacting outages.

### Business Value
- **Prevents outages**: Predict failures before they impact customers
- **Reduces MTTR**: From reactive (hours) to proactive (minutes)
- **Cost savings**: Eliminate emergency on-call escalations
- **Improved SLA**: Maintain 99.99% uptime for Vault clusters

### Technical Approach
- **Data Collection**: Enhanced monitoring with 50+ features
- **ML Models**: Random Forest (failure prediction) + Isolation Forest (anomaly detection)
- **Integration**: Seamless Splunk integration with existing observability stack
- **Automation**: Predictive alerts → Automated remediation workflows

---

## Architecture Components

```
┌─────────────────────────────────────────────────────────────┐
│                    DATA COLLECTION                           │
│  • Enhanced Python monitor (300s intervals)                  │
│  • Collects 50+ features: response time, trends, failures   │
│  • Sends to Splunk HEC (vault_ad_monitoring index)          │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                   FEATURE ENGINEERING                        │
│  • Time windows: 15m, 1h, 4h, 24h aggregations             │
│  • Trend detection: rate of change calculations             │
│  • Pattern recognition: consecutive failures, anomalies     │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                     ML PREDICTION                            │
│  • Random Forest: 24h failure probability                   │
│  • Isolation Forest: Anomaly detection                      │
│  • Risk scoring: 0-100 scale with severity levels          │
│  • Predictions every 5 minutes                              │
└─────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────┐
│                   ALERTING & ACTION                          │
│  • Splunk alerts → PagerDuty (P1), Slack, Email            │
│  • Risk-based thresholds: Critical (80+), High (50+)       │
│  • Actionable recommendations for SRE team                  │
└─────────────────────────────────────────────────────────────┘
```

---

## Prerequisites

### Infrastructure
- Ubuntu 20.04+ or RHEL 8+ servers for running ML services
- Python 3.10+
- Access to Vault clusters with AD authentication configured
- Splunk 8.0+ with HEC enabled

### Vault Requirements
- Vault Enterprise with AD auth method configured
- Valid Vault tokens with permissions:
  - `auth/<mount>/config` (read)
  - `auth/<mount>/groups` (read)
- Network connectivity from monitoring server to Vault

### Splunk Requirements
- Index: `vault_ad_monitoring` (create if doesn't exist)
- HEC token with write access
- Splunk search API access for model training

### Historical Data
- **Minimum**: 7 days of monitoring data
- **Recommended**: 30+ days for robust models
- If starting fresh, run monitoring for 7-14 days before training

---

## Deployment Guide

### Phase 1: Quick Start (30 minutes)

1. **Clone and Setup**
```bash
# Create project directory
sudo mkdir -p /opt/vault-ad-ml
cd /opt/vault-ad-ml

# Copy POC files
cp vault_ad_monitor_enhanced.py .
cp vault_ad_ml_service.py .
cp deploy_poc.sh .
chmod +x deploy_poc.sh

# Run automated setup
sudo ./deploy_poc.sh
# Select: "1. Setup Environment"
```

2. **Configure Credentials**
```bash
# Edit environment file
sudo nano /etc/default/vault-ad-monitor

# Set these variables:
VAULT_PRIMARY_TOKEN=hvs.CAES...
VAULT_DR_TOKEN=hvs.CAES...
SPLUNK_HEC_URL=https://splunk.company.com:8088/services/collector
SPLUNK_HEC_TOKEN=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
SPLUNK_URL=https://splunk.company.com:8089
SPLUNK_TOKEN=your_splunk_api_token
```

3. **Deploy Monitoring**
```bash
sudo ./deploy_poc.sh
# Select: "2. Deploy Monitoring"
# Select: "5. Start Services"

# Verify monitoring is working
sudo systemctl status vault-ad-monitor
sudo journalctl -u vault-ad-monitor -f
```

4. **Wait for Data Collection**
- Let monitoring run for 7-14 days
- Verify data in Splunk: `index=vault_ad_monitoring sourcetype="vault:ad:health"`
- Need at least 1000 data points for training

5. **Train Models**
```bash
# Check if enough data exists
# In Splunk: index=vault_ad_monitoring | stats count

# If count > 1000, train models
sudo ./deploy_poc.sh
# Select: "4. Initial Training"

# This will take 5-15 minutes
# Models saved to /opt/vault-ad-ml/models/
```

6. **Start Predictions**
```bash
# Predictions run automatically every 5 minutes via systemd timer
sudo systemctl status vault-ad-predict.timer

# Verify predictions
# In Splunk: index=vault_ad_monitoring sourcetype="vault:ad:prediction"
```

---

### Phase 2: Splunk Configuration (20 minutes)

1. **Create Index**
```
Settings > Indexes > New Index
Name: vault_ad_monitoring
Max Size: 10GB (adjust based on your needs)
```

2. **Configure HEC**
```
Settings > Data Inputs > HTTP Event Collector > New Token
Name: vault-ad-monitoring
Source type: Automatic
Index: vault_ad_monitoring
Copy token to /etc/default/vault-ad-monitor
```

3. **Import Alerts**
- Open `splunk_config.txt`
- Create 4 saved searches:
  1. "Critical Risk Score" → PagerDuty P1
  2. "High Risk" → Slack #vault-monitoring
  3. "Anomaly Detection" → Slack
  4. "Model Drift" → Email to ML team

4. **Create Dashboard**
```
Create New Dashboard > "Vault AD Health Monitoring"
Add panels from splunk_config.txt:
- Risk Score Timeline
- Current Risk Levels (pie chart)
- Response Time Trends
- Success Rate
- Recent Anomalies (table)
```

---

## Testing & Validation

### Test 1: Data Collection Verification

**Goal**: Confirm monitoring is collecting data

```bash
# Check monitoring logs
sudo journalctl -u vault-ad-monitor -n 50

# Expected output:
# "Checking cluster: prod-vault-primary"
# "Sent data to Splunk for cluster prod-vault-primary"
# No ERROR messages

# Verify in Splunk
index=vault_ad_monitoring sourcetype="vault:ad:health" 
| stats count by cluster
| where count > 10
```

**Success Criteria**:
- ✅ Logs show successful checks every 5 minutes
- ✅ Data visible in Splunk within 2 minutes
- ✅ All configured clusters present

---

### Test 2: Feature Engineering Validation

**Goal**: Verify features are being calculated correctly

```bash
# In Splunk, check feature completeness
index=vault_ad_monitoring sourcetype="vault:ad:health"
| stats 
    avg(response_time_mean_20) as avg_rt,
    avg(success_rate_20) as avg_sr,
    count(consecutive_failures) as has_failures
by cluster
```

**Success Criteria**:
- ✅ `avg_rt` is reasonable (0.1-5.0 seconds typical)
- ✅ `avg_sr` is close to 1.0 (100% success)
- ✅ Features populated after 20 data points per cluster

---

### Test 3: Model Training Validation

**Goal**: Confirm models train successfully on historical data

```bash
# Manual training with verbose output
cd /opt/vault-ad-ml
source venv/bin/activate
python vault_ad_ml_service.py --train --days 30

# Expected output:
# "Fetched XXXX records from Splunk"
# "Training data prepared: XXXX samples, YY positive cases"
# Classification report with precision/recall
# "Models saved successfully"
```

**Success Criteria**:
- ✅ Training completes without errors
- ✅ At least 1000 training samples
- ✅ Model files created: `/opt/vault-ad-ml/models/*.pkl`
- ✅ F1 score > 0.7 on cross-validation
- ✅ False positive rate < 10%

---

### Test 4: Prediction Accuracy

**Goal**: Validate predictions are reasonable and actionable

```bash
# Run prediction manually
python vault_ad_ml_service.py --predict

# Check predictions in Splunk
index=vault_ad_monitoring sourcetype="vault:ad:prediction"
| stats 
    avg(risk_score) as avg_risk,
    max(risk_score) as max_risk,
    count(eval(severity="CRITICAL")) as critical_count,
    count(eval(is_anomaly=true)) as anomaly_count
by cluster
```

**Success Criteria**:
- ✅ Predictions generated every 5 minutes
- ✅ Risk scores mostly LOW/MEDIUM during normal operation
- ✅ Anomaly detection rate < 10%
- ✅ No continuous CRITICAL alerts (would indicate false positives)

---

### Test 5: Alert Integration

**Goal**: Verify alerts fire correctly and reach the right channels

```bash
# Simulate high risk scenario (modify thresholds temporarily)
# In Splunk alert configuration, lower threshold to 30

# Or, inject test prediction
curl -k -H "Authorization: Splunk $SPLUNK_HEC_TOKEN" \
  https://splunk.company.com:8088/services/collector \
  -d '{
    "index": "vault_ad_monitoring",
    "sourcetype": "vault:ad:prediction",
    "event": {
      "cluster": "test-cluster",
      "risk_score": 85,
      "severity": "CRITICAL",
      "failure_probability": 0.89,
      "recommendations": ["TEST: Rotate credentials immediately"]
    }
  }'

# Check if alert fired
# PagerDuty: Incident created
# Slack: Message in #vault-alerts
# Email: Sent to SRE team
```

**Success Criteria**:
- ✅ CRITICAL alert triggers within 1 minute
- ✅ PagerDuty incident created with correct severity
- ✅ Slack notification includes cluster name and recommendations
- ✅ Alert throttling works (no duplicate alerts within 15 min)

---

### Test 6: End-to-End Scenario

**Goal**: Simulate a real failure and validate the entire pipeline

**Setup**: Schedule an AD bind password change to cause a known failure

```bash
# Day 0: Current state (healthy)
# Monitor: risk_score = 15, severity = LOW

# Day 1: Introduce degradation (increase AD server latency)
# Monitor detects: response_time_trend = +2.0s
# ML predicts: risk_score = 45, severity = MEDIUM
# Alert: Slack notification sent

# Day 2: Continue degradation
# Monitor detects: success_rate_trend = -0.15, consecutive_failures = 2
# ML predicts: risk_score = 75, severity = HIGH
# Alert: PagerDuty (P2) + Slack

# Day 3: Failure occurs
# Monitor detects: current_success = false
# ML predicted: 72 hours in advance
# SRE responds: Proactive credential rotation prevents extended outage
```

**Success Criteria**:
- ✅ Failure predicted 24-72 hours in advance
- ✅ Risk score escalated appropriately (LOW → MEDIUM → HIGH → CRITICAL)
- ✅ Alerts delivered to correct channels based on severity
- ✅ Recommendations actionable and correct
- ✅ MTTR reduced by 50%+ vs reactive approach

---

## Success Metrics (90-Day POC)

### Primary KPIs

| Metric | Target | Measurement |
|--------|--------|-------------|
| **Failure Prediction Accuracy** | >70% | True positives / (True positives + False negatives) |
| **Early Warning Time** | 24-48 hours | Time between CRITICAL alert and actual failure |
| **False Positive Rate** | <10% | False positives / Total predictions |
| **MTTR Reduction** | >50% | Compare pre-POC vs during-POC incident resolution time |
| **Prevented Outages** | >2 | Number of proactive fixes before customer impact |

### Secondary Metrics

- **Alert Fatigue**: <5 alerts per week per cluster
- **Model Drift**: Retrain weekly, accuracy degradation <10%
- **Data Quality**: >95% successful monitoring checks
- **Integration Success**: 100% of alerts delivered to configured channels

### Evaluation Criteria

**After 30 days**:
- [ ] Models trained successfully with >1000 samples
- [ ] Predictions running continuously
- [ ] At least 1 real failure predicted correctly
- [ ] No critical bugs or service interruptions

**After 60 days**:
- [ ] >70% prediction accuracy on actual failures
- [ ] False positive rate <15%
- [ ] SRE team actively using dashboard
- [ ] At least 1 proactive remediation performed

**After 90 days**:
- [ ] All primary KPIs met
- [ ] Demonstrable MTTR improvement
- [ ] Team confidence in predictions (survey)
- [ ] Executive stakeholder support for production rollout

**GO/NO-GO Decision**:
- **GO to Production**: 3/5 primary KPIs met + positive SRE feedback
- **Extend POC**: 2/5 primary KPIs met + identified improvements
- **Sunset**: <2/5 primary KPIs met or negative team sentiment

---

## Troubleshooting

### Issue: No Data in Splunk

**Symptoms**:
```
index=vault_ad_monitoring | stats count
# Returns: 0 events
```

**Solutions**:
1. Check HEC token: `curl -k -H "Authorization: Splunk $SPLUNK_HEC_TOKEN" $SPLUNK_HEC_URL`
2. Verify index exists: Settings > Indexes > vault_ad_monitoring
3. Check firewall: `telnet splunk.company.com 8088`
4. Review logs: `sudo journalctl -u vault-ad-monitor -n 100`
5. Test manual HEC send:
```bash
curl -k -H "Authorization: Splunk $SPLUNK_HEC_TOKEN" \
  $SPLUNK_HEC_URL \
  -d '{"event": {"test": "hello"}}'
# Should return: {"text":"Success","code":0}
```

---

### Issue: Models Not Training

**Symptoms**:
```
python vault_ad_ml_service.py --train
# Error: "Insufficient data for training"
```

**Solutions**:
1. Check data volume in Splunk:
```
index=vault_ad_monitoring sourcetype="vault:ad:health" 
| stats count
# Need >1000 events
```
2. Verify time range: Need data spanning 7+ days
3. Check for missing features:
```
index=vault_ad_monitoring sourcetype="vault:ad:health"
| fieldsummary
# All feature fields should have >90% present
```
4. Run monitoring longer: Wait 7-14 days for sufficient data
5. Check Splunk API connectivity:
```bash
curl -k -H "Authorization: Bearer $SPLUNK_TOKEN" \
  "$SPLUNK_URL/services/search/jobs" \
  -d "search=index=vault_ad_monitoring | head 1" \
  -d "output_mode=json"
```

---

### Issue: High False Positive Rate

**Symptoms**:
- Constant CRITICAL alerts
- Predicted failures don't materialize

**Solutions**:
1. **Retrain with more data**: Increase `--days 60`
2. **Adjust risk thresholds** in Splunk alerts:
   - CRITICAL: risk_score >= 85 (instead of 80)
   - HIGH: risk_score >= 60 (instead of 50)
3. **Review baseline**: Check if "normal" has changed
```
index=vault_ad_monitoring sourcetype="vault:ad:health"
earliest=-30d latest=-7d
| stats avg(response_time_mean_20) as baseline_rt by cluster
# Compare to current avg(response_time_mean_20)
```
4. **Tune model hyperparameters**:
   - Increase `min_samples_leaf` in Random Forest (reduce overfitting)
   - Adjust `contamination` in Isolation Forest (lower = fewer anomalies)

---

### Issue: Predictions Not Running

**Symptoms**:
- No `vault:ad:prediction` events in Splunk
- Timer shows active but no logs

**Solutions**:
1. Check timer status: `sudo systemctl status vault-ad-predict.timer`
2. Check service status: `sudo systemctl status vault-ad-predict.service`
3. Run manually to see errors:
```bash
cd /opt/vault-ad-ml
source venv/bin/activate
python vault_ad_ml_service.py --predict
```
4. Verify models exist: `ls -la /opt/vault-ad-ml/models/`
5. Check logs: `sudo journalctl -u vault-ad-predict -n 100`

---

## Next Steps After POC Success

1. **Productionize**:
   - Deploy to production Vault clusters
   - Implement high-availability for ML service
   - Set up model versioning and A/B testing

2. **Expand Scope**:
   - Add other auth methods (LDAP, OIDC)
   - Monitor storage backend health
   - Predict replication issues (POC5)

3. **Automate Remediation**:
   - Auto-rotate credentials on CRITICAL alerts
   - Auto-scale Vault clusters on capacity predictions
   - Self-healing workflows for common issues

4. **Integrate with ITSM**:
   - ServiceNow incident creation
   - Automatic runbook suggestions
   - Change management integration

---

## Cost Analysis

### POC Costs (90 days)

- **Compute**: 1x t3.medium EC2 (~$30/month) = $90
- **Splunk Storage**: 10GB index (~$5/month) = $15
- **Development Time**: 40 hours SRE + 20 hours ML = $10K (internal)
- **Total**: ~$10,105

### Production ROI (Annual)

**Costs**:
- Compute: $360/year
- Splunk: $60/year
- Maintenance: 10 hours/quarter = $5K/year
- **Total**: $5,420/year

**Savings**:
- Prevented outages: 4 per year × $50K/outage = $200K
- Reduced MTTR: 50% × 20 incidents × 2 hours × $200/hour = $4K
- Reduced on-call escalations: 10 per year × $500 = $5K
- **Total**: $209K/year

**Net ROI**: 3,758% annually

---

## Contact & Support

- **POC Owner**: [Your Name] - [email]
- **Technical Lead**: [ML Engineer] - [email]
- **Escalation**: #vault-sre-team Slack channel
- **Documentation**: https://wiki.company.com/vault/ml-monitoring

---

## Appendix: File Inventory

```
/opt/vault-ad-ml/
├── vault_ad_monitor_enhanced.py    # Enhanced monitoring script
├── vault_ad_ml_service.py          # ML training & prediction service
├── deploy_poc.sh                   # Automated deployment script
├── splunk_config.txt               # Splunk alerts & dashboards
├── README.md                       # This file
├── venv/                           # Python virtual environment
├── models/                         # Trained ML models
│   ├── failure_predictor.pkl
│   ├── anomaly_detector.pkl
│   ├── scaler.pkl
│   └── metadata.json
└── logs/                           # Service logs (in /var/log/vault-ad-ml)
    ├── monitor.log
    ├── monitor.error.log
    ├── predict.log
    └── retrain.log

/etc/systemd/system/
├── vault-ad-monitor.service        # Monitoring systemd service
├── vault-ad-predict.service        # Prediction service
├── vault-ad-predict.timer          # 5-minute prediction timer
├── vault-ad-retrain.service        # Weekly retraining service
└── vault-ad-retrain.timer          # Weekly retraining timer

/etc/default/
└── vault-ad-monitor                # Environment variables & credentials
```

---

**Last Updated**: 2025-12-10
**Version**: 1.0.0
**Status**: POC Ready
