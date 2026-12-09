"""
===============================================================================
FILE: server/main.py
MODULE: FastAPI Web Server & REST API Gateway (with Per-Repo RBAC)
===============================================================================
"""

import sys
from pathlib import Path
from typing import Literal, Optional

# Add server directory to sys.path so we can import from src
server_dir = Path(__file__).resolve().parent
if str(server_dir) not in sys.path:
    sys.path.append(str(server_dir))

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.auth import (
    create_access_token,
    get_current_user,
    get_optional_user,
    hash_password,
    verify_password,
)
from src.db import (
    create_user,
    delete_repo_record,
    get_repo,
    get_user_by_email,
    get_user_repo_role,
    has_min_role,
    init_db,
    list_accessible_repos,
    list_repo_shares,
    remove_repo_share,
    update_repo_visibility,
    upsert_repo_share,
)
from src.indexer import (
    delete_repo_collection,
    get_local_embedding_function,
    index_repository,
)
from src.rag_engine import answer_question

# Initialize SQLite tables on startup
init_db()

# Warmup embedding model on server boot so user indexing requests never hang or timeout
try:
    print("[Startup] Initializing and warming up local ONNX embedding engine...")
    _warmup_fn = get_local_embedding_function()
    _warmup_fn(["warmup"])
    print("[Startup] Local ONNX embedding engine is warm and ready!")
except Exception as _e:
    print(f"[Startup] Embedding warmup notice: {_e}")

app = FastAPI(
    title="Codebase Intelligence RAG API",
    description="A production-grade, zero-cost Code RAG backend with per-repository RBAC.",
    version="1.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# -----------------------------------------------------------------------------
# Pydantic Schemas
# -----------------------------------------------------------------------------
class AuthRequest(BaseModel):
    email: str = Field(..., example="dev@example.com")
    password: str = Field(..., min_length=6, example="secret123")


class IndexRepoRequest(BaseModel):
    repo_url: str = Field(
        ...,
        description="Public GitHub repository URL to clone and index",
        example="https://github.com/psf/requests",
    )
    visibility: Literal["private", "public"] = Field(
        default="private",
        description="Repository visibility ('private' or 'public')",
    )
    repo_id: Optional[str] = Field(
        default=None,
        description="Optional existing repo_id when an editor/owner re-indexes a shared repo",
    )


class QueryCodebaseRequest(BaseModel):
    repo_id: Optional[str] = Field(
        default=None,
        description="Unique repository ID",
    )
    repo_name: Optional[str] = Field(
        default=None,
        description="Fallback repository name",
    )
    question: str = Field(
        ...,
        description="Natural language question about the codebase",
        example="How does session management handle cookies?",
    )
    strict_mode: bool = Field(default=False)
    top_k: int = Field(default=5, ge=1, le=15)


class VisibilityRequest(BaseModel):
    visibility: Literal["private", "public"]


class ShareRepoRequest(BaseModel):
    email: str = Field(..., example="teammate@example.com")
    role: Literal["viewer", "editor"] = Field(default="viewer")


# -----------------------------------------------------------------------------
# Helper: RBAC Guard
# -----------------------------------------------------------------------------
def _require_repo_role(repo_id: str, user_id: Optional[str], min_role: str):
    repo = get_repo(repo_id)
    if not repo:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Repository '{repo_id}' not found.",
        )
    actual_role = get_user_repo_role(repo["repo_id"], user_id)
    if not has_min_role(actual_role, min_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access denied. Requires '{min_role}' permission for this repository.",
        )
    return repo, actual_role


# -----------------------------------------------------------------------------
# System & Auth Endpoints
# -----------------------------------------------------------------------------
@app.get("/", tags=["Root"])
def root_endpoint():
    return {
        "message": "Welcome to the Codebase Intelligence RAG API!",
        "interactive_docs": "/docs",
        "health_check": "/api/health",
    }


@app.get("/api/health", tags=["System"])
def health_check():
    return {"status": "healthy", "service": "codebase-rag-backend"}


@app.post("/api/auth/register", tags=["Auth"])
def register(request: AuthRequest):
    email = request.email.strip().lower()
    if "@" not in email or "." not in email:
        raise HTTPException(status_code=400, detail="Please provide a valid email address.")
    if get_user_by_email(email):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = create_user(email=email, password_hash=hash_password(request.password))
    token = create_access_token(user["id"], user["email"])
    return {"token": token, "user": user}


@app.post("/api/auth/login", tags=["Auth"])
def login(request: AuthRequest):
    email = request.email.strip().lower()
    user_row = get_user_by_email(email)
    if not user_row or not verify_password(request.password, user_row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_access_token(user_row["id"], user_row["email"])
    return {"token": token, "user": {"id": user_row["id"], "email": user_row["email"]}}


@app.get("/api/auth/me", tags=["Auth"])
def get_me(current_user=Depends(get_current_user)):
    return {"user": current_user}


# -----------------------------------------------------------------------------
# Repository & Per-Repo RBAC Endpoints
# -----------------------------------------------------------------------------
@app.get("/api/repos", tags=["Repositories"])
def get_indexed_repositories(current_user=Depends(get_optional_user)):
    try:
        user_id = current_user["id"] if current_user else None
        repos = list_accessible_repos(user_id)
        return {"count": len(repos), "repositories": repos}
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to fetch repositories: {str(e)}",
        )


@app.post("/api/index", tags=["Repositories"])
def index_new_repository(
    request: IndexRepoRequest,
    current_user=Depends(get_current_user),
):
    repo_url = request.repo_url.strip()
    if not repo_url.startswith("http"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid repository URL. Please provide a valid HTTP/HTTPS GitHub URL.",
        )

    owner_id = current_user["id"]
    target_repo_id = request.repo_id
    visibility = request.visibility

    if target_repo_id:
        existing_repo, _ = _require_repo_role(target_repo_id, owner_id, "editor")
        owner_id = existing_repo["owner_id"]
        visibility = existing_repo["visibility"]
        target_repo_id = existing_repo["repo_id"]

    try:
        stats = index_repository(
            repo_url=repo_url,
            owner_id=owner_id,
            visibility=visibility,
            repo_id=target_repo_id,
        )
        return {
            "status": "success",
            "message": f"Successfully indexed repository: {stats['repo_name']}",
            "stats": stats,
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Indexing failed: {str(e)}",
        )


@app.patch("/api/repos/{repo_id}/visibility", tags=["RBAC & Sharing"])
def set_repo_visibility(
    repo_id: str,
    request: VisibilityRequest,
    current_user=Depends(get_current_user),
):
    repo, _ = _require_repo_role(repo_id, current_user["id"], "owner")
    update_repo_visibility(repo["repo_id"], request.visibility)
    return {"repo_id": repo["repo_id"], "visibility": request.visibility}


@app.get("/api/repos/{repo_id}/shares", tags=["RBAC & Sharing"])
def get_shares(repo_id: str, current_user=Depends(get_current_user)):
    repo, _ = _require_repo_role(repo_id, current_user["id"], "owner")
    return {"repo_id": repo["repo_id"], "shares": list_repo_shares(repo["repo_id"])}


@app.post("/api/repos/{repo_id}/shares", tags=["RBAC & Sharing"])
def add_or_update_share(
    repo_id: str,
    request: ShareRepoRequest,
    current_user=Depends(get_current_user),
):
    repo, _ = _require_repo_role(repo_id, current_user["id"], "owner")
    target_user = get_user_by_email(request.email)
    if not target_user:
        raise HTTPException(
            status_code=404,
            detail=f"No registered user found with email '{request.email}'. Ask them to sign up first.",
        )
    if target_user["id"] == current_user["id"]:
        raise HTTPException(status_code=400, detail="You are already the owner of this repository.")
    upsert_repo_share(repo["repo_id"], target_user["id"], request.role)
    return {
        "repo_id": repo["repo_id"],
        "user_id": target_user["id"],
        "email": target_user["email"],
        "role": request.role,
    }


@app.delete("/api/repos/{repo_id}/shares/{target_user_id}", tags=["RBAC & Sharing"])
def delete_share(
    repo_id: str,
    target_user_id: str,
    current_user=Depends(get_current_user),
):
    repo, _ = _require_repo_role(repo_id, current_user["id"], "owner")
    remove_repo_share(repo["repo_id"], target_user_id)
    return {"status": "removed", "repo_id": repo["repo_id"], "user_id": target_user_id}


@app.delete("/api/repos/{repo_id}", tags=["Repositories"])
def delete_repository(repo_id: str, current_user=Depends(get_current_user)):
    repo, _ = _require_repo_role(repo_id, current_user["id"], "owner")
    delete_repo_collection(repo["repo_id"])
    delete_repo_record(repo["repo_id"])
    return {"status": "deleted", "repo_id": repo["repo_id"]}


# -----------------------------------------------------------------------------
# RAG Query Endpoint (Protected by Per-Repo RBAC)
# -----------------------------------------------------------------------------
@app.post("/api/query", tags=["RAG Intelligence"])
def query_repository_codebase(
    request: QueryCodebaseRequest,
    current_user=Depends(get_optional_user),
):
    lookup_key = request.repo_id or request.repo_name
    if not lookup_key:
        raise HTTPException(status_code=400, detail="Please provide 'repo_id' or 'repo_name'.")

    user_id = current_user["id"] if current_user else None
    existing_repo, _ = _require_repo_role(lookup_key, user_id, "viewer")

    try:
        result = answer_question(
            repo_id=existing_repo["repo_id"],
            question=request.question,
            top_k=request.top_k,
            strict_mode=request.strict_mode,
        )

        clean_repo_url = existing_repo.get("repo_url", "").rstrip("/")
        if clean_repo_url.endswith(".git"):
            clean_repo_url = clean_repo_url[:-4]

        enriched_citations = []
        for c in result.get("citations", []):
            start = c.get("start_line", 1)
            end = c.get("end_line", 1)
            line_anchor = f"#L{start}-L{end}" if start != end else f"#L{start}"
            github_url = (
                f"{clean_repo_url}/blob/HEAD/{c.get('file_path', '')}{line_anchor}"
                if clean_repo_url
                else None
            )
            code_text = c.get("code") or c.get("snippet", "")
            enriched_citations.append(
                {
                    **c,
                    "snippet": code_text,
                    "code": code_text,
                    "github_url": github_url,
                }
            )

        return {
            "repo_id": existing_repo["repo_id"],
            "repo_name": existing_repo["repo_name"],
            "question": request.question,
            "strict_mode": request.strict_mode,
            "answer": result["answer"],
            "citations": enriched_citations,
            "cached": result.get("cached", False),
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to answer question: {str(e)}",
        )


if __name__ == "__main__":
    import uvicorn

    print("Starting FastAPI server on http://localhost:8000 ...")
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
