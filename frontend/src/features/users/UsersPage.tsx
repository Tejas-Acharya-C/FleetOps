import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { createUser, deactivateUser, listUsers } from "../../api/users";
import { PaginationControls } from "../../components/ui/PaginationControls";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { User, UserRole } from "../../types/api";
import { useAuth } from "../auth/AuthContext";

const PAGE_SIZE = 20;

export function UsersPage() {
  const { user: currentUser } = useAuth();
  const [users, setUsers] = useState<User[]>([]);
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<UserRole>("DISPATCHER");
  const [deactivatingId, setDeactivatingId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadUsers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setUsers(await listUsers(PAGE_SIZE, skip));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load users.");
    } finally {
      setLoading(false);
    }
  }, [skip]);

  useEffect(() => {
    void loadUsers();
  }, [loadUsers]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setSubmitting(true);
    try {
      await createUser({ full_name: fullName, email, password, role });
      setFullName("");
      setEmail("");
      setPassword("");
      setSuccess("User created successfully.");
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to create user.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDeactivate(target: User) {
    if (!window.confirm(`Deactivate user ${target.email}?`)) return;
    setError(null);
    setSuccess(null);
    setDeactivatingId(target.id);
    try {
      await deactivateUser(target.id);
      setSuccess(`Deactivated ${target.email}.`);
      await loadUsers();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to deactivate user.");
    } finally {
      setDeactivatingId(null);
    }
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">User Management</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        <h3>Create Organization User</h3>
        <form onSubmit={handleCreate} className="form-grid">
          <div className="field">
            <label htmlFor="u-name">Full Name</label>
            <input id="u-name" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="u-email">Email</label>
            <input id="u-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="u-pass">Password (min 8 chars)</label>
            <input
              id="u-pass"
              type="password"
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label htmlFor="u-role">Role</label>
            <select id="u-role" value={role} onChange={(e) => setRole(e.target.value as UserRole)}>
              <option value="ADMIN">ADMIN</option>
              <option value="DISPATCHER">DISPATCHER</option>
              <option value="DRIVER">DRIVER</option>
            </select>
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Creating..." : "Create User"}
            </button>
          </div>
        </form>
      </div>

      <div className="card">
        <h3>Users ({users.length})</h3>
        {loading ? (
          <p className="muted">Loading users...</p>
        ) : users.length === 0 ? (
          <p className="muted">No users found.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td>{u.full_name}</td>
                    <td>{u.email}</td>
                    <td>
                      <StatusBadge status={u.role} />
                    </td>
                    <td>
                      <StatusBadge status={u.is_active ? "ACTIVE" : "INACTIVE"} />
                    </td>
                    <td>
                      {u.is_active && u.id !== currentUser?.id ? (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={deactivatingId === u.id}
                          onClick={() => void handleDeactivate(u)}
                        >
                          {deactivatingId === u.id ? "Deactivating..." : "Deactivate"}
                        </button>
                      ) : (
                        <span className="muted">{u.id === currentUser?.id ? "Current user" : "—"}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <PaginationControls
          skip={skip}
          pageSize={PAGE_SIZE}
          itemCount={users.length}
          onPageChange={setSkip}
        />
      </div>
    </div>
  );
}
