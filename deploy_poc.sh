#!/bin/bash
# Deployment and Orchestration Script for Vault AD Predictive Monitoring POC

set -e

# ============================================================
# Configuration
# ============================================================

PROJECT_DIR="/opt/vault-ad-ml"
VENV_DIR="$PROJECT_DIR/venv"
LOG_DIR="/var/log/vault-ad-ml"
SYSTEMD_DIR="/etc/systemd/system"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo_info() {
    echo -e "${GREEN}[INFO]${NC} $1"
}

echo_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

echo_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# ============================================================
# Phase 1: Environment Setup
# ============================================================

setup_environment() {
    echo_info "Setting up environment..."
    
    # Create directories
    sudo mkdir -p $PROJECT_DIR
    sudo mkdir -p $LOG_DIR
    sudo mkdir -p $PROJECT_DIR/models
    
    # Install system dependencies
    echo_info "Installing system dependencies..."
    sudo apt-get update
    sudo apt-get install -y python3.10 python3.10-venv python3-pip
    
    # Create Python virtual environment
    echo_info "Creating Python virtual environment..."
    python3.10 -m venv $VENV_DIR
    source $VENV_DIR/bin/activate
    
    # Install Python dependencies
    echo_info "Installing Python dependencies..."
    pip install --upgrade pip
    pip install \
        requests \
        pandas \
        numpy \
        scikit-learn \
        joblib \
        python-ldap \
        pytz
    
    echo_info "Environment setup complete!"
}

# ============================================================
# Phase 2: Deploy Monitoring Script
# ============================================================

deploy_monitoring() {
    echo_info "Deploying enhanced monitoring script..."
    
    # Copy script
    sudo cp vault_ad_monitor_enhanced.py $PROJECT_DIR/
    sudo chmod +x $PROJECT_DIR/vault_ad_monitor_enhanced.py
    
    # Create systemd service for monitoring
    cat <<EOF | sudo tee $SYSTEMD_DIR/vault-ad-monitor.service
[Unit]
Description=Vault AD Bind Account Monitor
After=network.target

[Service]
Type=simple
User=vault
Group=vault
WorkingDirectory=$PROJECT_DIR
Environment="PATH=$VENV_DIR/bin"
Environment="PYTHONUNBUFFERED=1"
ExecStart=$VENV_DIR/bin/python $PROJECT_DIR/vault_ad_monitor_enhanced.py
Restart=always
RestartSec=30
StandardOutput=append:$LOG_DIR/monitor.log
StandardError=append:$LOG_DIR/monitor.error.log

# Environment variables (set these in /etc/default/vault-ad-monitor)
EnvironmentFile=-/etc/default/vault-ad-monitor

[Install]
WantedBy=multi-user.target
EOF
    
    # Create environment file template
    cat <<EOF | sudo tee /etc/default/vault-ad-monitor
# Vault Configuration
VAULT_PRIMARY_TOKEN=your_token_here
VAULT_DR_TOKEN=your_token_here

# Splunk Configuration
SPLUNK_HEC_URL=https://splunk.example.com:8088/services/collector
SPLUNK_HEC_TOKEN=your_hec_token_here
EOF
    
    echo_info "Monitoring service deployed!"
    echo_warn "IMPORTANT: Edit /etc/default/vault-ad-monitor with your credentials"
}

# ============================================================
# Phase 3: Deploy ML Service
# ============================================================

deploy_ml_service() {
    echo_info "Deploying ML prediction service..."
    
    # Copy script
    sudo cp vault_ad_ml_service.py $PROJECT_DIR/
    sudo chmod +x $PROJECT_DIR/vault_ad_ml_service.py
    
    # Create systemd service for predictions
    cat <<EOF | sudo tee $SYSTEMD_DIR/vault-ad-predict.service
[Unit]
Description=Vault AD ML Prediction Service
After=network.target

[Service]
Type=oneshot
User=vault
Group=vault
WorkingDirectory=$PROJECT_DIR
Environment="PATH=$VENV_DIR/bin"
ExecStart=$VENV_DIR/bin/python $PROJECT_DIR/vault_ad_ml_service.py --predict
StandardOutput=append:$LOG_DIR/predict.log
StandardError=append:$LOG_DIR/predict.error.log

# Environment variables
EnvironmentFile=-/etc/default/vault-ad-monitor
EOF
    
    # Create systemd timer for periodic predictions (every 5 minutes)
    cat <<EOF | sudo tee $SYSTEMD_DIR/vault-ad-predict.timer
[Unit]
Description=Vault AD ML Prediction Timer
Requires=vault-ad-predict.service

[Timer]
OnBootSec=5min
OnUnitActiveSec=5min
Unit=vault-ad-predict.service

[Install]
WantedBy=timers.target
EOF
    
    # Create weekly retraining service
    cat <<EOF | sudo tee $SYSTEMD_DIR/vault-ad-retrain.service
[Unit]
Description=Vault AD ML Model Retraining
After=network.target

[Service]
Type=oneshot
User=vault
Group=vault
WorkingDirectory=$PROJECT_DIR
Environment="PATH=$VENV_DIR/bin"
ExecStart=$VENV_DIR/bin/python $PROJECT_DIR/vault_ad_ml_service.py --train --days 30
StandardOutput=append:$LOG_DIR/retrain.log
StandardError=append:$LOG_DIR/retrain.error.log

# Environment variables
EnvironmentFile=-/etc/default/vault-ad-monitor
EOF
    
    # Create weekly retraining timer
    cat <<EOF | sudo tee $SYSTEMD_DIR/vault-ad-retrain.timer
[Unit]
Description=Weekly Vault AD ML Model Retraining
Requires=vault-ad-retrain.service

[Timer]
OnCalendar=Sun 02:00
Persistent=true
Unit=vault-ad-retrain.service

[Install]
WantedBy=timers.target
EOF
    
    echo_info "ML service deployed!"
}

# ============================================================
# Phase 4: Initial Model Training
# ============================================================

initial_training() {
    echo_info "Starting initial model training..."
    echo_warn "This requires at least 7 days of historical data in Splunk"
    
    source $VENV_DIR/bin/activate
    cd $PROJECT_DIR
    
    python vault_ad_ml_service.py --train --days 30
    
    if [ $? -eq 0 ]; then
        echo_info "Initial training complete!"
    else
        echo_error "Training failed - check logs at $LOG_DIR/retrain.log"
        return 1
    fi
}

# ============================================================
# Phase 5: Start Services
# ============================================================

start_services() {
    echo_info "Starting services..."
    
    # Reload systemd
    sudo systemctl daemon-reload
    
    # Enable and start monitoring
    sudo systemctl enable vault-ad-monitor.service
    sudo systemctl start vault-ad-monitor.service
    
    # Enable and start prediction timer
    sudo systemctl enable vault-ad-predict.timer
    sudo systemctl start vault-ad-predict.timer
    
    # Enable weekly retraining timer
    sudo systemctl enable vault-ad-retrain.timer
    sudo systemctl start vault-ad-retrain.timer
    
    # Check status
    echo_info "Service status:"
    sudo systemctl status vault-ad-monitor.service --no-pager
    sudo systemctl status vault-ad-predict.timer --no-pager
    
    echo_info "Services started!"
}

# ============================================================
# Phase 6: Deploy Splunk Configuration
# ============================================================

deploy_splunk_config() {
    echo_info "Deploying Splunk configuration..."
    
    cat <<'EOF'

=============================================================
MANUAL STEPS: Splunk Configuration
=============================================================

1. CREATE INDEXES
   - Go to Settings > Indexes
   - Create index: vault_ad_monitoring

2. ENABLE HEC (HTTP Event Collector)
   - Go to Settings > Data Inputs > HTTP Event Collector
   - Create new token: vault-ad-monitoring
   - Select index: vault_ad_monitoring
   - Save token to /etc/default/vault-ad-monitor

3. CREATE ALERTS
   - Import alert configurations from splunk_config.txt
   - Configure PagerDuty integration
   - Configure Slack webhook

4. CREATE DASHBOARDS
   - Create new dashboard: "Vault AD Health"
   - Add panels from splunk_config.txt

5. VERIFY DATA FLOW
   - Check that events are flowing: index=vault_ad_monitoring
   - Verify sourcetypes: vault:ad:health, vault:ad:prediction

=============================================================

EOF
}

# ============================================================
# Phase 7: Health Check
# ============================================================

health_check() {
    echo_info "Running health check..."
    
    # Check if services are running
    if systemctl is-active --quiet vault-ad-monitor.service; then
        echo_info "✓ Monitoring service is running"
    else
        echo_error "✗ Monitoring service is not running"
    fi
    
    if systemctl is-active --quiet vault-ad-predict.timer; then
        echo_info "✓ Prediction timer is active"
    else
        echo_error "✗ Prediction timer is not active"
    fi
    
    # Check if models exist
    if [ -f "$PROJECT_DIR/models/failure_predictor.pkl" ]; then
        echo_info "✓ ML models are trained"
    else
        echo_warn "✗ ML models not found - run initial training"
    fi
    
    # Check logs for errors
    if tail -n 50 $LOG_DIR/monitor.error.log 2>/dev/null | grep -q "ERROR"; then
        echo_warn "⚠ Errors found in monitor logs - check $LOG_DIR/monitor.error.log"
    else
        echo_info "✓ No recent errors in monitor logs"
    fi
    
    # Display recent log entries
    echo_info "Recent monitoring activity:"
    tail -n 5 $LOG_DIR/monitor.log 2>/dev/null || echo "No logs yet"
}

# ============================================================
# Main Orchestration
# ============================================================

main() {
    echo_info "=== Vault AD Predictive Monitoring POC Deployment ==="
    echo ""
    
    PS3='Select deployment phase: '
    options=(
        "Full Deployment (All Phases)"
        "1. Setup Environment"
        "2. Deploy Monitoring"
        "3. Deploy ML Service"
        "4. Initial Training"
        "5. Start Services"
        "6. Deploy Splunk Config"
        "7. Health Check"
        "Quit"
    )
    
    select opt in "${options[@]}"
    do
        case $opt in
            "Full Deployment (All Phases)")
                setup_environment
                deploy_monitoring
                deploy_ml_service
                echo_warn "Edit /etc/default/vault-ad-monitor before continuing..."
                read -p "Press enter when ready..."
                initial_training
                start_services
                deploy_splunk_config
                health_check
                break
                ;;
            "1. Setup Environment")
                setup_environment
                ;;
            "2. Deploy Monitoring")
                deploy_monitoring
                ;;
            "3. Deploy ML Service")
                deploy_ml_service
                ;;
            "4. Initial Training")
                initial_training
                ;;
            "5. Start Services")
                start_services
                ;;
            "6. Deploy Splunk Config")
                deploy_splunk_config
                ;;
            "7. Health Check")
                health_check
                ;;
            "Quit")
                break
                ;;
            *) echo "Invalid option $REPLY";;
        esac
    done
    
    echo ""
    echo_info "=== Deployment Complete ==="
    echo_info "Next steps:"
    echo "  1. Configure credentials in /etc/default/vault-ad-monitor"
    echo "  2. Follow Splunk configuration steps"
    echo "  3. Monitor logs: journalctl -u vault-ad-monitor -f"
    echo "  4. View predictions: journalctl -u vault-ad-predict -f"
}

# Run main if script is executed (not sourced)
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi
