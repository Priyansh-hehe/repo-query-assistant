# 🚀 Project Commands & Run Cheat Sheet

This document compiles all primary commands used to run, test, develop, and deploy the **Intelligent Code Query Engine**.

---

## 1. Quick Start (Running the Application Locally)

### A. Run Backend (FastAPI)
Open a terminal in the project root (`c:\Disk D\Codes\project-2`):

```powershell
# 1. Activate the Virtual Environment (PowerShell)
.venv\Scripts\Activate.ps1

# 2. Run the FastAPI Server (Port 8000)
python backend/main.py
```
> Server runs at: `http://localhost:8000` (API Docs at `http://localhost:8000/docs`)

---

### B. Run Frontend (Next.js)
Open a second terminal in the project root:

```powershell
# 1. Navigate to frontend directory
cd frontend

# 2. Start Next.js Development Server (Port 3000)
npm run dev
```
> App runs at: `http://localhost:3000`

---

## 2. Virtual Environment (`venv`) Management

```powershell
# Create venv explicitly with Python 3.14 (One-time setup)
& "C:\Disk D\Python 3.14\python.exe" -m venv .venv

# Fix PowerShell Execution Policy if activation script is blocked
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# Activate venv in PowerShell
.venv\Scripts\Activate.ps1

# Activate venv in Command Prompt (cmd)
.venv\Scripts\activate.bat

# Activate venv in Git Bash
source .venv/Scripts/activate

# Deactivate venv
deactivate

# Install / Update backend dependencies inside venv
python -m pip install -r backend/requirements.txt
```

---

## 3. Backend Testing & Verification Scripts

Run these from the project root with `(.venv)` activated:

```powershell
# 1. Test Ingestion & Git Repository Cloning
python backend/test_clone.py

# 2. Test Tree-sitter AST Parsing & Chunking
python backend/test_parser.py

# 3. Test ONNX Embeddings & ChromaDB Indexing
python backend/test_indexer.py

# 4. Test Google Gemini API Connection & Models
python backend/test_gemini.py
python backend/check_models.py

# 5. Test Full GraphRAG Retrieval & Citations
python backend/test_rag.py

# 6. Pre-download ChromaDB ONNX model (useful before deployment)
python backend/download_model.py
```

---

## 4. Frontend Commands

Run these inside the `frontend/` directory (`cd frontend`):

```powershell
# Install Node dependencies
npm install

# Start development server with Turbopack / Next.js
npm run dev

# Build production bundle for deployment validation
npm run build

# Run production server locally after building
npm run start

# Lint frontend code
npm run lint
```

---

## 5. Deployment Commands & Configurations

### A. Render (Backend Deployment)
* **Root Directory**: `backend` (or leave root and configure paths)
* **Build Command**:
  ```bash
  pip install -r requirements.txt && python download_model.py
  ```
* **Start Command**:
  ```bash
  uvicorn main:app --host 0.0.0.0 --port $PORT
  ```
* **Environment Variables**:
  * `GEMINI_API_KEY`: `<your_gemini_api_key>`
  * `PYTHON_VERSION`: `3.11.9` (or `3.12.0`)

### B. Vercel (Frontend Deployment)
* **Root Directory**: `frontend`
* **Framework Preset**: `Next.js`
* **Environment Variables**:
  * `NEXT_PUBLIC_API_URL`: `https://<your-render-backend-url>.onrender.com`

---

## 6. Git & Version Control Reference

```powershell
# Check status of modified files
git status

# Stage changes
git add .

# Commit changes
git commit -m "feat: your descriptive commit message"

# Push to GitHub
git push origin main
```
