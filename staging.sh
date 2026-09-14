#!/bin/bash
# Staging server for Halal Tech Daily
# Usage: ./staging.sh start|stop|status

PORT=8081
PIDFILE=/tmp/newsletter-staging.pid
APP_DIR=/home/ec2-user/newsletter
VENV=/usr/local/lib/hermes-agent/venv/bin

case "$1" in
  start)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
      echo "Staging already running (PID $(cat $PIDFILE))"
      exit 0
    fi
    echo "Starting staging server on port $PORT..."
    cd "$APP_DIR"
    $VENV/gunicorn --bind 0.0.0.0:$PORT --workers 2 --timeout 120 app:app &
    echo $! > "$PIDFILE"
    sleep 2
    if kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
      echo "Staging running on http://localhost:$PORT (PID $(cat $PIDFILE))"
    else
      echo "Failed to start staging server"
      rm -f "$PIDFILE"
      exit 1
    fi
    ;;
  stop)
    if [ -f "$PIDFILE" ]; then
      kill "$(cat $PIDFILE)" 2>/dev/null
      rm -f "$PIDFILE"
      echo "Staging server stopped"
    else
      echo "Staging not running"
    fi
    ;;
  status)
    if [ -f "$PIDFILE" ] && kill -0 "$(cat $PIDFILE)" 2>/dev/null; then
      echo "Staging running on port $PORT (PID $(cat $PIDFILE))"
    else
      echo "Staging not running"
      rm -f "$PIDFILE" 2>/dev/null
    fi
    ;;
  *)
    echo "Usage: $0 {start|stop|status}"
    exit 1
    ;;
esac
