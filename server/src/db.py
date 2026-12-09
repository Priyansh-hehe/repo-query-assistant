"""
===============================================================================
FILE: server/src/db.py
MODULE: SQLite Relational Metadata, Users, Per-Repo RBAC, GraphRAG & Query Cache
===============================================================================
"""

import hashlib
import json
import sqlite3
import uuid
from typing import Any, Dict, List, Optional

from src.config import SQLITE_DB_PATH

ROLE_RANK = {"viewer": 1, "editor": 2, "owner": 3}


def get_db_connection() -> sqlite3.Connection:
    """Creates a thread-safe connection to the local SQLite database."""
    conn = sqlite3.connect(str(SQLITE_DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def _table_columns(cursor: sqlite3.Cursor, table_name: str) -> List[str]:
    cursor.execute(f"PRAGMA table_info({table_name});")
    return [row["name"] for row in cursor.fetchall()]


def init_db():
    """Initializes SQLite tables and migrates legacy single-tenant data safely."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Users table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)

    # 2. Repositories table (with migration if legacy schema exists)
    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='repositories';")
    repos_exists = cursor.fetchone() is not None

    if repos_exists:
        cols = _table_columns(cursor, "repositories")
        if "repo_id" not in cols:
            cursor.execute("ALTER TABLE repositories RENAME TO repositories_legacy;")
            cursor.execute("""
                CREATE TABLE repositories (
                    repo_id TEXT PRIMARY KEY,
                    repo_name TEXT NOT NULL,
                    repo_url TEXT NOT NULL,
                    local_path TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    visibility TEXT NOT NULL DEFAULT 'private',
                    total_chunks INTEGER DEFAULT 0,
                    indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(owner_id, repo_name)
                );
            """)
            cursor.execute("""
                INSERT INTO repositories (repo_id, repo_name, repo_url, local_path, owner_id, visibility, total_chunks, indexed_at)
                SELECT repo_name, repo_name, repo_url, local_path, 'legacy', 'public', total_chunks, indexed_at
                FROM repositories_legacy;
            """)
            cursor.execute("DROP TABLE repositories_legacy;")
    else:
        cursor.execute("""
            CREATE TABLE repositories (
                repo_id TEXT PRIMARY KEY,
                repo_name TEXT NOT NULL,
                repo_url TEXT NOT NULL,
                local_path TEXT NOT NULL,
                owner_id TEXT NOT NULL,
                visibility TEXT NOT NULL DEFAULT 'private',
                total_chunks INTEGER DEFAULT 0,
                indexed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(owner_id, repo_name)
            );
        """)

    # 3. Per-Repository RBAC Shares table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS repo_shares (
            repo_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('viewer', 'editor')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (repo_id, user_id)
        );
    """)

    # 4. Persistent Query Cache table (scoped by repo_id)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS query_cache (
            cache_key TEXT PRIMARY KEY,
            repo_id TEXT NOT NULL,
            repo_name TEXT NOT NULL,
            question TEXT NOT NULL,
            strict_mode INTEGER NOT NULL,
            answer TEXT NOT NULL,
            citations_json TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    cache_cols = _table_columns(cursor, "query_cache")
    if "repo_id" not in cache_cols:
        cursor.execute("ALTER TABLE query_cache ADD COLUMN repo_id TEXT NOT NULL DEFAULT '';")
        cursor.execute("UPDATE query_cache SET repo_id = repo_name WHERE repo_id = '';")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_query_cache_repo ON query_cache(repo_id);")

    # 5. Code Dependencies & Topological Call Graph (scoped by repo_id)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS code_dependencies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            repo_id TEXT NOT NULL,
            repo_name TEXT NOT NULL,
            source_file TEXT NOT NULL,
            source_entity TEXT NOT NULL,
            target_file TEXT,
            target_entity TEXT NOT NULL,
            relation_type TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    dep_cols = _table_columns(cursor, "code_dependencies")
    if "repo_id" not in dep_cols:
        cursor.execute("ALTER TABLE code_dependencies ADD COLUMN repo_id TEXT NOT NULL DEFAULT '';")
        cursor.execute("UPDATE code_dependencies SET repo_id = repo_name WHERE repo_id = '';")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_dep_repo_source ON code_dependencies(repo_id, source_file, source_entity);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_dep_repo_target ON code_dependencies(repo_id, target_entity);")

    conn.commit()
    conn.close()


# =============================================================================
# User Management
# =============================================================================

def create_user(email: str, password_hash: str) -> Dict[str, Any]:
    clean_email = email.strip().lower()
    user_id = uuid.uuid4().hex
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO users (id, email, password_hash) VALUES (?, ?, ?)",
        (user_id, clean_email, password_hash),
    )
    conn.commit()
    conn.close()
    return {"id": user_id, "email": clean_email}


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    clean_email = email.strip().lower()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE email = ?", (clean_email,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


# =============================================================================
# Repository & Per-Repo RBAC Methods
# =============================================================================

def get_user_owned_repo_by_name(owner_id: str, repo_name: str) -> Optional[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT * FROM repositories WHERE owner_id = ? AND repo_name = ?",
        (owner_id, repo_name),
    )
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def register_or_update_repo(
    repo_id: str,
    repo_name: str,
    repo_url: str,
    local_path: str,
    owner_id: str,
    visibility: str = "private",
    total_chunks: int = 0,
):
    """Inserts a new repository record or updates chunk count and timestamp."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO repositories (repo_id, repo_name, repo_url, local_path, owner_id, visibility, total_chunks, indexed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(repo_id) DO UPDATE SET
            repo_url = excluded.repo_url,
            local_path = excluded.local_path,
            total_chunks = excluded.total_chunks,
            indexed_at = CURRENT_TIMESTAMP;
    """, (repo_id, repo_name, repo_url, local_path, owner_id, visibility, total_chunks))
    conn.commit()
    conn.close()


def get_repo(repo_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves a single repository record by repo_id (with fallback to repo_name)."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM repositories WHERE repo_id = ?", (repo_id,))
    row = cursor.fetchone()
    if not row:
        cursor.execute("SELECT * FROM repositories WHERE repo_name = ? LIMIT 1", (repo_id,))
        row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_user_repo_role(repo_id: str, user_id: Optional[str]) -> Optional[str]:
    """
    Resolves the effective RBAC role ('owner' | 'editor' | 'viewer') for a user on a repo.
    Returns None if the user has no access.
    """
    repo = get_repo(repo_id)
    if not repo:
        return None
    if user_id and repo["owner_id"] == user_id:
        return "owner"
    if user_id:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT role FROM repo_shares WHERE repo_id = ? AND user_id = ?",
            (repo["repo_id"], user_id),
        )
        share = cursor.fetchone()
        conn.close()
        if share:
            return share["role"]
    if repo["visibility"] == "public":
        return "viewer"
    return None


def has_min_role(actual_role: Optional[str], required_role: str) -> bool:
    if not actual_role:
        return False
    return ROLE_RANK.get(actual_role, 0) >= ROLE_RANK.get(required_role, 99)


def list_accessible_repos(user_id: Optional[str]) -> List[Dict[str, Any]]:
    """Lists all repositories accessible to the user, annotated with their effective role."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if user_id:
        cursor.execute("""
            SELECT
                r.*,
                u.email AS owner_email,
                CASE
                    WHEN r.owner_id = ? THEN 'owner'
                    WHEN rs.role IS NOT NULL THEN rs.role
                    ELSE 'viewer'
                END AS role
            FROM repositories r
            LEFT JOIN users u ON u.id = r.owner_id
            LEFT JOIN repo_shares rs ON rs.repo_id = r.repo_id AND rs.user_id = ?
            WHERE r.owner_id = ? OR rs.user_id IS NOT NULL OR r.visibility = 'public'
            ORDER BY r.indexed_at DESC
        """, (user_id, user_id, user_id))
    else:
        cursor.execute("""
            SELECT
                r.*,
                u.email AS owner_email,
                'viewer' AS role
            FROM repositories r
            LEFT JOIN users u ON u.id = r.owner_id
            WHERE r.visibility = 'public'
            ORDER BY r.indexed_at DESC
        """)
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def update_repo_visibility(repo_id: str, visibility: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("UPDATE repositories SET visibility = ? WHERE repo_id = ?", (visibility, repo_id))
    conn.commit()
    conn.close()


def upsert_repo_share(repo_id: str, user_id: str, role: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO repo_shares (repo_id, user_id, role)
        VALUES (?, ?, ?)
        ON CONFLICT(repo_id, user_id) DO UPDATE SET role = excluded.role;
    """, (repo_id, user_id, role))
    conn.commit()
    conn.close()


def remove_repo_share(repo_id: str, user_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM repo_shares WHERE repo_id = ? AND user_id = ?", (repo_id, user_id))
    conn.commit()
    conn.close()


def list_repo_shares(repo_id: str) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT rs.repo_id, rs.user_id, u.email, rs.role, rs.created_at
        FROM repo_shares rs
        JOIN users u ON u.id = rs.user_id
        WHERE rs.repo_id = ?
        ORDER BY rs.created_at DESC
    """, (repo_id,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]


def delete_repo_record(repo_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM repo_shares WHERE repo_id = ?", (repo_id,))
    cursor.execute("DELETE FROM query_cache WHERE repo_id = ?", (repo_id,))
    cursor.execute("DELETE FROM code_dependencies WHERE repo_id = ?", (repo_id,))
    cursor.execute("DELETE FROM repositories WHERE repo_id = ?", (repo_id,))
    conn.commit()
    conn.close()


# =============================================================================
# Persistent Query Cache Methods
# =============================================================================

def generate_cache_key(repo_id: str, question: str, strict_mode: bool) -> str:
    clean_q = " ".join(question.strip().lower().split())
    raw_key = f"{repo_id}:strict={int(strict_mode)}:{clean_q}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def get_cached_query(repo_id: str, question: str, strict_mode: bool) -> Optional[Dict[str, Any]]:
    key = generate_cache_key(repo_id, question, strict_mode)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT answer, citations_json FROM query_cache WHERE cache_key = ?", (key,))
    row = cursor.fetchone()
    conn.close()

    if row:
        return {
            "answer": row["answer"],
            "citations": json.loads(row["citations_json"]),
            "cached": True,
        }
    return None


def set_cached_query(
    repo_id: str,
    repo_name: str,
    question: str,
    strict_mode: bool,
    answer: str,
    citations: List[Dict[str, Any]],
):
    key = generate_cache_key(repo_id, question, strict_mode)
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO query_cache (cache_key, repo_id, repo_name, question, strict_mode, answer, citations_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(cache_key) DO UPDATE SET
            answer = excluded.answer,
            citations_json = excluded.citations_json,
            created_at = CURRENT_TIMESTAMP;
    """, (key, repo_id, repo_name, question, int(strict_mode), answer, json.dumps(citations)))
    conn.commit()
    conn.close()


def clear_repo_cache(repo_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM query_cache WHERE repo_id = ?", (repo_id,))
    conn.commit()
    conn.close()


# =============================================================================
# GraphRAG: AST Dependency & Call Graph Methods
# =============================================================================

def record_dependencies(repo_id: str, repo_name: str, dependencies: List[Dict[str, Any]]):
    if not dependencies:
        return
    conn = get_db_connection()
    cursor = conn.cursor()
    records = [
        (
            repo_id,
            repo_name,
            dep["source_file"],
            dep["source_entity"],
            dep.get("target_file"),
            dep["target_entity"],
            dep["relation_type"],
        )
        for dep in dependencies
    ]
    cursor.executemany("""
        INSERT INTO code_dependencies (repo_id, repo_name, source_file, source_entity, target_file, target_entity, relation_type)
        VALUES (?, ?, ?, ?, ?, ?, ?);
    """, records)
    conn.commit()
    conn.close()


def clear_repo_dependencies(repo_id: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM code_dependencies WHERE repo_id = ?", (repo_id,))
    conn.commit()
    conn.close()


def get_entity_dependencies(repo_id: str, entity_name: str, file_path: Optional[str] = None) -> Dict[str, List[str]]:
    conn = get_db_connection()
    cursor = conn.cursor()

    result: Dict[str, List[str]] = {
        "calls": [],
        "imports": [],
        "called_by": [],
        "imported_by": [],
    }

    if file_path and entity_name and entity_name != "file":
        cursor.execute("""
            SELECT target_entity, relation_type
            FROM code_dependencies
            WHERE repo_id = ? AND source_file = ? AND source_entity = ? AND relation_type = 'CALLS'
        """, (repo_id, file_path, entity_name))
    elif entity_name and entity_name != "file":
        cursor.execute("""
            SELECT target_entity, relation_type
            FROM code_dependencies
            WHERE repo_id = ? AND source_entity = ? AND relation_type = 'CALLS'
        """, (repo_id, entity_name))
    else:
        cursor.execute("SELECT 1 WHERE 0")

    for row in cursor.fetchall():
        target = row["target_entity"]
        if target not in result["calls"]:
            result["calls"].append(target)

    if file_path:
        cursor.execute("""
            SELECT target_entity, target_file
            FROM code_dependencies
            WHERE repo_id = ? AND source_file = ? AND relation_type = 'IMPORTS'
        """, (repo_id, file_path))
        for row in cursor.fetchall():
            mod = f"{row['target_file']} ({row['target_entity']})" if row["target_file"] else row["target_entity"]
            if mod not in result["imports"]:
                result["imports"].append(mod)

    if entity_name and entity_name != "file":
        cursor.execute("""
            SELECT source_file, source_entity, relation_type
            FROM code_dependencies
            WHERE repo_id = ? AND target_entity = ?
        """, (repo_id, entity_name))

        for row in cursor.fetchall():
            rel = row["relation_type"]
            src_file = row["source_file"]
            src_entity = row["source_entity"]

            if rel == "CALLS":
                caller_str = f"{src_file} ({src_entity})" if src_entity != "file" else src_file
                if caller_str not in result["called_by"]:
                    result["called_by"].append(caller_str)
            elif rel == "IMPORTS":
                if src_file not in result["imported_by"]:
                    result["imported_by"].append(src_file)

    conn.close()
    return result
