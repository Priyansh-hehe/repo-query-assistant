/**
 * ===============================================================================
 * FILE: client/src/services/api.ts
 * MODULE: Centralized REST API Service Client (with JWT Auth & Per-Repo RBAC)
 * ===============================================================================
 */

const rawUrl = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const API_BASE_URL = rawUrl.trim().replace(/\/+$/, "");

const TOKEN_KEY = "rqa_auth_token";
const USER_KEY = "rqa_auth_user";

export interface AuthUser {
  id: string;
  email: string;
}

export interface AuthResponse {
  token: string;
  user: AuthUser;
}

export interface HealthResponse {
  status: string;
  service: string;
}

export type RepoRole = "owner" | "editor" | "viewer";
export type RepoVisibility = "private" | "public";

export interface RepoMetadata {
  repo_id: string;
  repo_name: string;
  repo_url: string;
  owner_id: string;
  owner_email?: string;
  visibility: RepoVisibility;
  role: RepoRole;
  total_chunks: number;
  indexed_at: string;
}

export interface RepoListResponse {
  count: number;
  repositories: RepoMetadata[];
}

export interface RepoShare {
  repo_id: string;
  user_id: string;
  email: string;
  role: "viewer" | "editor";
  created_at: string;
}

export interface IndexStats {
  repo_id: string;
  repo_name: string;
  visibility?: RepoVisibility;
  total_chunks: number;
  duration_seconds?: number;
}

export interface IndexResponse {
  status: string;
  message: string;
  stats: IndexStats;
}

export interface CitationDependencies {
  calls?: string[];
  imports?: string[];
  called_by?: string[];
  imported_by?: string[];
}

export interface Citation {
  file_path: string;
  entity_type?: string;
  entity_name: string;
  start_line: number;
  end_line: number;
  snippet?: string;
  code?: string;
  github_url?: string;
  dependencies?: CitationDependencies;
}

export interface QueryResponse {
  repo_id: string;
  repo_name: string;
  question: string;
  strict_mode: boolean;
  answer: string;
  citations: Citation[];
  cached?: boolean;
}

// =============================================================================
// Auth Storage Helpers
// =============================================================================

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): AuthUser | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AuthUser;
  } catch {
    return null;
  }
}

export function setStoredAuth(token: string, user: AuthUser): void {
  if (typeof window === "undefined") return;
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearStoredAuth(): void {
  if (typeof window === "undefined") return;
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

// =============================================================================
// Unified Fetch Handler
// =============================================================================

async function request<T>(endpoint: string, options?: RequestInit): Promise<T> {
  const url = `${API_BASE_URL}${endpoint}`;
  const token = getStoredToken();

  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options?.headers as Record<string, string> | undefined),
  };

  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }

  try {
    const response = await fetch(url, {
      ...options,
      headers,
    });

    if (!response.ok) {
      let errorMessage = `HTTP Error ${response.status}: ${response.statusText}`;
      try {
        const errorData = await response.json();
        if (errorData?.detail) {
          errorMessage = errorData.detail;
        }
      } catch {
        // Fallback to status text
      }
      throw new Error(errorMessage);
    }

    return (await response.json()) as T;
  } catch (error: unknown) {
    if (error instanceof Error) {
      throw error;
    }
    throw new Error("An unexpected network error occurred while contacting the server.");
  }
}

// =============================================================================
// Auth API Methods
// =============================================================================

export async function registerUser(email: string, password: string): Promise<AuthResponse> {
  const res = await request<AuthResponse>("/api/auth/register", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  setStoredAuth(res.token, res.user);
  return res;
}

export async function loginUser(email: string, password: string): Promise<AuthResponse> {
  const res = await request<AuthResponse>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  setStoredAuth(res.token, res.user);
  return res;
}

export async function getMe(): Promise<{ user: AuthUser }> {
  return request<{ user: AuthUser }>("/api/auth/me", {
    method: "GET",
    cache: "no-store",
  });
}

// =============================================================================
// Repository & RBAC API Methods
// =============================================================================

export async function checkHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/api/health", {
    method: "GET",
    cache: "no-store",
  });
}

export async function getRepositories(): Promise<RepoListResponse> {
  return request<RepoListResponse>("/api/repos", {
    method: "GET",
    cache: "no-store",
  });
}

export async function indexRepository(
  repoUrl: string,
  visibility: RepoVisibility = "private",
  repoId?: string
): Promise<IndexResponse> {
  return request<IndexResponse>("/api/index", {
    method: "POST",
    body: JSON.stringify({
      repo_url: repoUrl,
      visibility,
      repo_id: repoId,
    }),
  });
}

export async function updateRepoVisibility(
  repoId: string,
  visibility: RepoVisibility
): Promise<{ repo_id: string; visibility: RepoVisibility }> {
  return request(`/api/repos/${encodeURIComponent(repoId)}/visibility`, {
    method: "PATCH",
    body: JSON.stringify({ visibility }),
  });
}

export async function getRepoShares(
  repoId: string
): Promise<{ repo_id: string; shares: RepoShare[] }> {
  return request(`/api/repos/${encodeURIComponent(repoId)}/shares`, {
    method: "GET",
    cache: "no-store",
  });
}

export async function shareRepo(
  repoId: string,
  email: string,
  role: "viewer" | "editor"
): Promise<RepoShare> {
  return request(`/api/repos/${encodeURIComponent(repoId)}/shares`, {
    method: "POST",
    body: JSON.stringify({ email, role }),
  });
}

export async function revokeRepoShare(repoId: string, userId: string): Promise<void> {
  await request(`/api/repos/${encodeURIComponent(repoId)}/shares/${encodeURIComponent(userId)}`, {
    method: "DELETE",
  });
}

export async function deleteRepo(repoId: string): Promise<void> {
  await request(`/api/repos/${encodeURIComponent(repoId)}`, {
    method: "DELETE",
  });
}

export async function queryCodebase(
  repoId: string,
  question: string,
  strictMode: boolean = false,
  topK: number = 5
): Promise<QueryResponse> {
  return request<QueryResponse>("/api/query", {
    method: "POST",
    body: JSON.stringify({
      repo_id: repoId,
      question,
      strict_mode: strictMode,
      top_k: topK,
    }),
  });
}
