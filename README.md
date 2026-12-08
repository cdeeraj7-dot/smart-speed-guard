# Smart Speed Guard
Real-Time Automotive Safety and Speed Monitoring System using Arduino UNO Q, Edge AI, IoT and Cloud Monitoring

## Project Overview

Smart Speed Guard is an automotive safety and driver monitoring system designed for Arduino UNO Q (Qualcomm QRB2210). The project integrates real-time sensor telemetry, deterministic safety logic, and advanced driver behaviour analytics.

## Repository Structure

### Core System
- **`firmware/`** — Arduino MCU firmware for sensor acquisition and safety control
- **`ai/`** — Core AI modules for risk profiling and vision processing
- **`dashboard/`** — Original real-time telemetry dashboard
- **`backend/`** — Backend services
- **`docs/`** — Architecture, hardware, protocol and testing documentation

### Driver Behaviour Analytics Module
- **`driver-behaviour-analytics/`** — Standalone driver behaviour monitoring and analytics system

The Driver Behaviour Analytics module is an independent application with its own Python environment, ML models, dashboard and database. It analyzes driving patterns, detects events (harsh braking, rapid acceleration, sudden turns), calculates a multi-dimensional driver behaviour score, and provides historical trip reports.

**Key Features:**
- Machine learning-based behaviour classification (5 classes)
- Event detection with severity grading
- Multi-dimensional driver scoring (0-100 scale)
- Professional automotive dashboard with 6 pages
- SQLite-based trip and event persistence
- Portable JSON-based inference (6.1KB Decision Tree model)

**Technology Stack:**
- Python 3.12
- Scikit-learn (training), pure Python (inference)
- Streamlit + Plotly (dashboard)
- SQLite (storage)
- 71 automated tests

For complete documentation, installation instructions, and usage details, see:
[`driver-behaviour-analytics/README.md`](driver-behaviour-analytics/README.md)

## Safety Statement

The deterministic MCU safety layer remains independent and authoritative. The Driver Behaviour Analytics module is for monitoring, analysis, and driver feedback only. It does not control brakes, steering, throttle, or any safety-critical systems.

## Development Status

**Current Phase:** Phase 1 — Sensor integration, data validation, and analytics module implementation  
**Hardware Target:** Arduino UNO Q (Qualcomm QRB2210, 2GB RAM, Linux)  
**Development Platform:** Ubuntu 24.04, Python 3.12.3

See project documentation in `docs/` for architecture details, protocol specifications, and testing guidelines.
