# BLU+ Cloud-Accelerated Discharge AI (v2.0)

> **Cloud-Accelerated · Compliance Gated · Circuit Breaker Resilient · Deterministic Validation**

BLU+ Cloud-Accelerated Discharge AI is a production-grade, secure clinical pipeline that ingests multi-source patient documentation, processes it using cloud-based large language models (LLMs) with high resilience patterns, and generates structured, validated discharge summaries.

---

## Architecture Overview

```
                        POST /generate
                              │
                              ▼
    [ Compliance Gate Check ] ──( unsigned )──► HTTP 403 Forbidden
                              │ ( signed )
                              ▼
    [ Circuit Breaker Check ] ──( open )──────► HTTP 503 Service Unavailable
                              │ ( closed )
                              ▼
                L1: Document Ingestion & OCR
               (PDF extraction, Base64 parsing)
                              │
                              ▼
                   L2: Prompt Construction
             (Schema Hints & Guideline Injection)
                              │
                              ▼
                L3: Cloud LLM Synthesis
             (Groq / Google with Auto-Retry)
                              │
                              ▼
            L4: Deterministic Validation Engine
           (Clinical safety, Date & Dosage Rules)
                              │
                              ▼
                [ Local SQLite / File Storage ]
                              │
                              ▼
                     Verified Output JSON
```

---

## Key Features

1. **Compliance Gate**: Ensures patient data does not leave local networks without explicit agreement (`COMPLIANCE_GATE_SIGNED=true`).
2. **Circuit Breaker Pattern**: Monitored requests to external cloud providers (Groq/Google). Automatically trips on consecutive errors to prevent blocking downstream services.
3. **Robust Retry Logic**: Built-in exponential backoff to handle transient API issues elegantly.
4. **Deterministic Validation**: Independent check of generated output for critical safety conflicts (stop-order conflicts, date chronology errors, etc.) and schema consistency.
5. **Interactive Frontend Dashboard**: Real-time status overview, document uploading, and historical job review.

---

## Getting Started

### Prerequisites
- **Python 3.10+**
- **Node.js 18+** (for Frontend)
- External API keys (Groq and/or Google AI Studio)

### Backend Installation
1. **Navigate to the project root:**
   ```powershell
   cd "c:\Users\Akula\Downloads\online medical analysis"
   ```
2. **Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```
4. **Configure environment variables:**
   Copy the `.env` template and set your API keys:
   ```env
   COMPLIANCE_GATE_SIGNED=true
   TARGET_CLOUD_PROVIDER=groq
   GROQ_API_KEY=your_groq_key_here
   GOOGLE_API_KEY=your_gemini_key_here
   ```

### Frontend Installation
1. **Navigate to the frontend directory:**
   ```powershell
   cd frontend
   ```
2. **Install Node dependencies:**
   ```powershell
   npm install
   ```

---

## Running the Application

For convenience, batch startup scripts are provided in the root directory:

*   **To run the Backend Server (FastAPI):**
    Double-click `start_backend.bat` or run:
    ```powershell
    .\start_backend.bat
    ```
    API docs will be available at: [http://localhost:8000/docs](http://localhost:8000/docs)

*   **To run the Frontend Dashboard (React/Vite):**
    Double-click `start_frontend.bat` or run:
    ```powershell
    .\start_frontend.bat
    ```
    The UI will be accessible at: [http://localhost:5173](http://localhost:5173)

---

## API Reference

### Health Check
*   **GET `/health`**
*   Returns system status of the backend.

### System & Circuit Status
*   **GET `/status`**
*   Returns compliance status, default cloud provider, and current circuit breaker state.

### Generate Discharge Summary
*   **POST `/generate`**
*   **Request Format:**
    ```json
    {
      "documents": [
        {
          "doc_type": "admission_notes",
          "content": "Patient admitted on 2026-06-01...",
          "mime_type": "text/plain",
          "is_base64": false
        }
      ],
      "provider_override": "google"
    }
    ```
*   **Response Format:**
    ```json
    {
      "summary": "...",
      "validation": {
        "valid": true,
        "score": 1.0,
        "conflicts": []
      },
      "job_id": "8f8e3f..."
    }
    ```

---

## Running Tests

Unit tests are included to verify components under mock conditions:
```powershell
pytest tests/ -v
```
