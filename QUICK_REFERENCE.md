# Quick Reference Guide - Vault AD ML Monitoring

## Daily Operations

### Check Service Health
```bash
# All services status
sudo systemctl status vault-ad-monitor
sudo systemctl status vault-ad-predict.timer
sudo systemctl status vault-ad-retrain.timer

# View recent logs
sudo journalctl -u vault-ad-monitor --since "1 hour ago"
sudo journalctl -u vault-ad-predict --since "1 hour ago"

# Quick health check
tail -f /var/log/vault-ad-ml/monitor.log
```

### Restart Services
```bash
# Restart monitoring
sudo systemctl restart vault-ad-monitor

# Force a prediction run now
sudo systemctl start vault-ad-predict

# Reload configuration
sudo systemctl daemon-reload
sudo systemctl restart vault-ad-monitor
```

### Manual Operations
```bash
# Activate Python environment
cd /opt/vault-ad-ml
source venv/bin/activate

# Run prediction manually
python vault_ad_ml_service.py --predict

# Train models manually
python vault_ad_ml_service.py --train --days 30

# Run monitoring once (no continuous loop)
python vault_ad_monitor_enhanced.py
# Then Ctrl+C after one cycle
```

## Splunk Quick Queries

### Check Data Ingestion
```
index=vault_ad_monitoring 
| stats count by sourcetype cluster
| sort -count
```

### View Current Risk Scores
```
index=vault_ad_monitoring sourcetype="vault:ad:prediction"
| dedup cluster
| table cluster risk_score severity failure_probability recommendations
| sort -risk_score
```

### Investigate High Risk Cluster
```
index=vault_ad_monitoring cluster="prod-vault-primary"
| timechart span=10m 
    avg(risk_score) as risk
    avg(response_time_mean_20) as response_time
    avg(success_rate_20) as success_rate
```

### Recent Failures
```
index=vault_ad_monitoring sourcetype="vault:ad:health" current_success=0
| table _time cluster error response_time
| sort -_time
```

### Model Performance Check
```
index=vault_ad_monitoring sourcetype="vault:ad:prediction"
| timechart span=1h 
    avg(risk_score) as avg_risk
    count(eval(severity="CRITICAL")) as critical_alerts
    count(eval(is_anomaly=true)) as anomalies
```

## Troubleshooting Quick Fixes

### Problem: Monitoring stopped
```bash
# Check if service died
sudo systemctl status vault-ad-monitor

# Check for errors
sudo journalctl -u vault-ad-monitor -n 100 --no-pager | grep ERROR

# Common fixes:
# 1. Invalid Vault token - update /etc/default/vault-ad-monitor
# 2. Network issue - check connectivity to Vault
# 3. Splunk HEC down - check SPLUNK_HEC_URL
```

### Problem: High false positive rate
```bash
# 1. Check if baseline changed
# In Splunk:
index=vault_ad_monitoring sourcetype="vault:ad:health"
| stats avg(response_time_mean_20) as current_avg
# Compare to historical baseline

# 2. Retrain with more recent data
python vault_ad_ml_service.py --train --days 14

# 3. Adjust alert thresholds in Splunk
# Lower sensitivity: risk_score >= 85 for CRITICAL
```

### Problem: No predictions generated
```bash
# 1. Check if models exist
ls -la /opt/vault-ad-ml/models/

# 2. If missing, train models
python vault_ad_ml_service.py --train --days 30

# 3. Check prediction logs
sudo journalctl -u vault-ad-predict -n 50

# 4. Test prediction manually
python vault_ad_ml_service.py --predict
```

### Problem: Splunk not receiving data
```bash
# 1. Test HEC endpoint
curl -k -H "Authorization: Splunk $SPLUNK_HEC_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"event":"test"}' \
     $SPLUNK_HEC_URL

# 2. Check credentials
cat /etc/default/vault-ad-monitor | grep SPLUNK

# 3. Verify network
telnet $(echo $SPLUNK_HEC_URL | cut -d/ -f3 | cut -d: -f1) 8088
```

## Weekly Maintenance

### Monday: Review Predictions
- Check dashboard for any persistent HIGH/CRITICAL risk scores
- Investigate any anomalies flagged over weekend
- Review false positive rate

### Wednesday: Model Performance
- Check model drift metrics in Splunk
- Verify prediction accuracy on recent incidents
- Review feature importance trends

### Friday: Capacity Planning
- Check disk space: `/opt/vault-ad-ml/models/`
- Review Splunk index size
- Plan for any upcoming Vault maintenance

## Monthly Maintenance

### Week 1: Retrain Models
```bash
# Retrain with 60 days of data
python vault_ad_ml_service.py --train --days 60

# Compare performance metrics
# Old model: cat /opt/vault-ad-ml/models/metadata.json
# Review training output for accuracy improvements
```

### Week 2: Alert Tuning
- Review false positive/negative rates
- Adjust Splunk alert thresholds if needed
- Update on-call runbooks based on new patterns

### Week 3: Dashboard Updates
- Add new panels for emerging patterns
- Remove stale visualizations
- Share insights with broader team

### Week 4: Documentation
- Update runbooks with new learnings
- Document any new failure patterns
- Share success stories with stakeholders

## Emergency Procedures

### CRITICAL Alert Received
1. **Acknowledge** in PagerDuty (if applicable)
2. **Verify** in Splunk dashboard
3. **Check** Vault cluster health manually
4. **Review** recommendations from ML prediction
5. **Execute** remediation (usually credential rotation)
6. **Document** incident for model improvement

### False Positive (No Actual Failure)
1. Document in incident tracking system
2. Note characteristics of the false positive
3. Add to training data for next retraining
4. Consider adjusting alert threshold

### False Negative (Missed Failure)
1. **CRITICAL**: Document immediately
2. Pull logs from time period before failure
3. Analyze why model didn't predict
4. Retrain urgently with failure data
5. Consider temporary lowering of thresholds

## Useful Commands Cheat Sheet

```bash
# Service management
systemctl {start|stop|restart|status} vault-ad-monitor
systemctl {start|stop|restart|status} vault-ad-predict.timer

# Log viewing
journalctl -u vault-ad-monitor -f                    # Follow monitoring logs
journalctl -u vault-ad-predict --since today         # Today's predictions
journalctl -u vault-ad-retrain --since "1 week ago" # Recent retraining

# Model management
ls -lh /opt/vault-ad-ml/models/                      # Check model files
cat /opt/vault-ad-ml/models/metadata.json            # View model metadata
mv /opt/vault-ad-ml/models{,.backup}                 # Backup models
python vault_ad_ml_service.py --train --days 30      # Retrain

# Testing
python vault_ad_monitor_enhanced.py                  # Test monitoring
python vault_ad_ml_service.py --predict              # Test prediction
curl -k $SPLUNK_HEC_URL                              # Test Splunk HEC
```

## Contact Information

| Issue Type | Contact | Channel |
|------------|---------|---------|
| Service Down | SRE On-Call | PagerDuty |
| False Positives | ML Team | #ml-ops Slack |
| Model Performance | Data Science | ml-team@company.com |
| Splunk Issues | Observability | #splunk-support |
| Vault Access | Security Team | #security |

## Key Metrics to Watch

| Metric | Healthy Range | Alert If |
|--------|---------------|----------|
| Risk Score | 0-30 (LOW) | >80 (CRITICAL) |
| Response Time | <2.0s | >5.0s sustained |
| Success Rate | >95% | <90% for 1 hour |
| False Positive Rate | <10% | >20% |
| Data Points/Day | ~288 per cluster | <250 |

---

**For detailed documentation, see README.md**
**Last Updated**: 2025-12-10
