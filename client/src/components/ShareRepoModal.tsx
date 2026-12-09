"use client";

import React, { useEffect, useState, useCallback } from "react";
import {
  getRepoShares,
  RepoMetadata,
  RepoShare,
  RepoVisibility,
  revokeRepoShare,
  shareRepo,
  updateRepoVisibility,
} from "../services/api";

interface ShareRepoModalProps {
  repo: RepoMetadata | null;
  onClose: () => void;
  onUpdated: () => void;
}

export default function ShareRepoModal({ repo, onClose, onUpdated }: ShareRepoModalProps) {
  const [visibility, setVisibility] = useState<RepoVisibility>("private");
  const [shares, setShares] = useState<RepoShare[]>([]);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<"viewer" | "editor">("viewer");
  const [loadingShares, setLoadingShares] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  const loadShares = useCallback(async (repoId: string) => {
    setLoadingShares(true);
    setError(null);
    try {
      const res = await getRepoShares(repoId);
      setShares(res.shares);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load shares.");
    } finally {
      setLoadingShares(false);
    }
  }, []);

  useEffect(() => {
    if (repo) {
      setVisibility(repo.visibility);
      loadShares(repo.repo_id);
    }
  }, [repo, loadShares]);

  if (!repo) return null;

  const handleVisibilityToggle = async (nextVis: RepoVisibility) => {
    setIsSaving(true);
    setError(null);
    try {
      await updateRepoVisibility(repo.repo_id, nextVis);
      setVisibility(nextVis);
      onUpdated();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update visibility.");
    } finally {
      setIsSaving(false);
    }
  };

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inviteEmail.trim()) return;
    setIsSaving(true);
    setError(null);
    try {
      await shareRepo(repo.repo_id, inviteEmail.trim(), inviteRole);
      setInviteEmail("");
      await loadShares(repo.repo_id);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to share repository.");
    } finally {
      setIsSaving(false);
    }
  };

  const handleRevoke = async (userId: string) => {
    setIsSaving(true);
    setError(null);
    try {
      await revokeRepoShare(repo.repo_id, userId);
      await loadShares(repo.repo_id);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to remove access.");
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-lg bg-white dark:bg-zinc-950 border border-zinc-200 dark:border-zinc-800 rounded-2xl shadow-2xl overflow-hidden">
        <div className="px-6 py-4 border-b border-zinc-200 dark:border-zinc-800 flex items-center justify-between">
          <div>
            <h2 className="font-bold text-base text-zinc-900 dark:text-white">
              Share &amp; Access Control
            </h2>
            <p className="text-xs font-mono text-zinc-500 dark:text-zinc-400">
              {repo.repo_name}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-900"
          >
            ✕
          </button>
        </div>

        <div className="p-6 space-y-5">
          {error && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-600 dark:text-rose-400 text-xs">
              {error}
            </div>
          )}

          {/* Visibility Toggle */}
          <div className="flex items-center justify-between p-3.5 rounded-xl bg-zinc-50 dark:bg-zinc-900/60 border border-zinc-200 dark:border-zinc-800">
            <div>
              <p className="text-sm font-semibold text-zinc-900 dark:text-white">
                Visibility: {visibility === "public" ? "Public" : "Private"}
              </p>
              <p className="text-xs text-zinc-500 dark:text-zinc-400">
                {visibility === "public"
                  ? "Anyone with the app link can query this repo (viewer)."
                  : "Only you and invited collaborators can access this repo."}
              </p>
            </div>
            <div className="flex rounded-lg border border-zinc-200 dark:border-zinc-700 overflow-hidden text-xs font-semibold">
              <button
                type="button"
                disabled={isSaving}
                onClick={() => handleVisibilityToggle("private")}
                className={`px-3 py-1.5 ${
                  visibility === "private"
                    ? "bg-cyan-600 text-white"
                    : "bg-white dark:bg-zinc-900 text-zinc-600 dark:text-zinc-400"
                }`}
              >
                Private
              </button>
              <button
                type="button"
                disabled={isSaving}
                onClick={() => handleVisibilityToggle("public")}
                className={`px-3 py-1.5 ${
                  visibility === "public"
                    ? "bg-cyan-600 text-white"
                    : "bg-white dark:bg-zinc-900 text-zinc-600 dark:text-zinc-400"
                }`}
              >
                Public
              </button>
            </div>
          </div>

          {/* Invite Collaborator */}
          <form onSubmit={handleInvite} className="space-y-2">
            <label className="block text-xs font-semibold text-zinc-700 dark:text-zinc-300">
              Invite Collaborator by Email
            </label>
            <div className="flex gap-2">
              <input
                type="email"
                required
                value={inviteEmail}
                onChange={(e) => setInviteEmail(e.target.value)}
                placeholder="teammate@example.com"
                className="flex-1 px-3 py-2 rounded-xl bg-zinc-50 dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-800 text-sm text-zinc-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              />
              <select
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as "viewer" | "editor")}
                className="px-3 py-2 rounded-xl bg-zinc-50 dark:bg-zinc-900 border border-zinc-200 dark:border-zinc-800 text-xs font-semibold text-zinc-900 dark:text-white"
              >
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </select>
              <button
                type="submit"
                disabled={isSaving}
                className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-xs font-semibold"
              >
                Share
              </button>
            </div>
          </form>

          {/* Existing Shares */}
          <div className="space-y-2">
            <p className="text-xs font-semibold text-zinc-700 dark:text-zinc-300">
              People with Access
            </p>
            {loadingShares ? (
              <p className="text-xs text-zinc-500 animate-pulse">Loading...</p>
            ) : shares.length === 0 ? (
              <p className="text-xs text-zinc-500 dark:text-zinc-400 italic">
                Not shared with any individual users yet.
              </p>
            ) : (
              <div className="space-y-1.5 max-h-40 overflow-y-auto">
                {shares.map((s) => (
                  <div
                    key={s.user_id}
                    className="flex items-center justify-between px-3 py-2 rounded-xl bg-zinc-50 dark:bg-zinc-900/50 border border-zinc-200 dark:border-zinc-800 text-xs"
                  >
                    <span className="font-medium text-zinc-900 dark:text-zinc-100 truncate">
                      {s.email}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-600 dark:text-cyan-400 font-semibold uppercase text-[10px]">
                        {s.role}
                      </span>
                      <button
                        type="button"
                        onClick={() => handleRevoke(s.user_id)}
                        disabled={isSaving}
                        className="text-rose-500 hover:underline font-medium"
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
