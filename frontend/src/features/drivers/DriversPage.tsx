import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import {
  createDriver,
  deactivateDriver,
  listDrivers,
  listLinkableDriverUsers,
  updateDriver,
  type LinkableDriverUser,
} from "../../api/drivers";
import { PaginationControls } from "../../components/ui/PaginationControls";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Driver, DriverEmploymentStatus } from "../../types/api";
import { useAuth } from "../auth/AuthContext";

const PAGE_SIZE = 20;

export function DriversPage() {
  const { user: currentUser } = useAuth();
  const [drivers, setDrivers] = useState<Driver[]>([]);
  const [driverUsers, setDriverUsers] = useState<LinkableDriverUser[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [licenseNumber, setLicenseNumber] = useState("");
  const [licenseExpiry, setLicenseExpiry] = useState("");
  const [linkedUserId, setLinkedUserId] = useState("");
  const [employmentStatus, setEmploymentStatus] = useState<DriverEmploymentStatus>("ACTIVE");
  const [deactivatingId, setDeactivatingId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadLinkableUsers = useCallback(async () => {
    if (currentUser?.role !== "ADMIN") return;
    try {
      setDriverUsers(await listLinkableDriverUsers(editingId ?? undefined));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load linkable driver accounts.");
    }
  }, [currentUser?.role, editingId]);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await listDrivers({
        skip,
        limit: PAGE_SIZE,
        employment_status: statusFilter ? (statusFilter as DriverEmploymentStatus) : undefined,
      });
      setDrivers(list);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load drivers.");
    } finally {
      setLoading(false);
    }
  }, [skip, statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    void loadLinkableUsers();
  }, [loadLinkableUsers]);

  function resetForm() {
    setEditingId(null);
    setFullName("");
    setPhone("");
    setLicenseNumber("");
    setLicenseExpiry("");
    setLinkedUserId("");
    setEmploymentStatus("ACTIVE");
  }

  function startEdit(d: Driver) {
    setEditingId(d.id);
    setFullName(d.full_name);
    setPhone(d.phone ?? "");
    setLicenseNumber(d.license_number);
    setLicenseExpiry(d.license_expiry_date ?? "");
    setLinkedUserId(d.user_id ?? "");
    setEmploymentStatus(d.employment_status);
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setSubmitting(true);
    try {
      const basePayload = {
        full_name: fullName,
        phone: phone.trim() || null,
        license_number: licenseNumber,
        license_expiry_date: licenseExpiry || null,
        employment_status: employmentStatus,
      };
      const payload =
        currentUser?.role === "ADMIN"
          ? { ...basePayload, user_id: linkedUserId || null }
          : basePayload;
      if (editingId) {
        await updateDriver(editingId, payload);
        setSuccess("Driver updated.");
      } else {
        await createDriver(payload);
        setSuccess("Driver created.");
      }
      resetForm();
      await Promise.all([loadData(), loadLinkableUsers()]);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to save driver.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDeactivate(d: Driver) {
    if (!window.confirm(`Set driver ${d.full_name} to INACTIVE?`)) return;
    setError(null);
    setSuccess(null);
    setDeactivatingId(d.id);
    try {
      await deactivateDriver(d.id);
      setSuccess(`Driver ${d.full_name} deactivated.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to deactivate driver.");
    } finally {
      setDeactivatingId(null);
    }
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Drivers</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        <h3>{editingId ? "Edit Driver" : "Add Driver"}</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          A driver profile can be created without a login account, but must be linked to an active DRIVER account before dispatch.
        </p>
        <form onSubmit={handleSubmit} className="form-grid">
          <div className="field">
            <label htmlFor="d-name">Full Name</label>
            <input id="d-name" value={fullName} onChange={(e) => setFullName(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="d-license">License Number</label>
            <input id="d-license" value={licenseNumber} onChange={(e) => setLicenseNumber(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="d-phone">Phone</label>
            <input id="d-phone" value={phone} onChange={(e) => setPhone(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="d-exp">License Expiry</label>
            <input id="d-exp" type="date" value={licenseExpiry} onChange={(e) => setLicenseExpiry(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="d-status">Employment Status</label>
            <select
              id="d-status"
              value={employmentStatus}
              onChange={(e) => setEmploymentStatus(e.target.value as DriverEmploymentStatus)}
            >
              <option value="ACTIVE">ACTIVE</option>
              <option value="ON_LEAVE">ON_LEAVE</option>
              <option value="INACTIVE">INACTIVE</option>
              <option value="TERMINATED">TERMINATED</option>
            </select>
          </div>
          {currentUser?.role === "ADMIN" ? (
            <div className="field">
              <label htmlFor="d-user">Linked User Account (optional)</label>
              <select id="d-user" value={linkedUserId} onChange={(e) => setLinkedUserId(e.target.value)}>
                <option value="">None</option>
                {driverUsers.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.full_name} ({u.email}){!u.is_active ? " — Inactive" : ""}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            <div className="field" style={{ justifyContent: "flex-end" }}>
              <span className="muted">Account linking is restricted to administrators.</span>
            </div>
          )}
          <div className="actions-row" style={{ alignItems: "flex-end" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Saving..." : editingId ? "Update Driver" : "Create Driver"}
            </button>
            {editingId && (
              <button type="button" className="btn btn-secondary" onClick={resetForm}>
                Cancel
              </button>
            )}
          </div>
        </form>
      </div>

      <div className="card">
        <div className="page-header" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Driver Roster ({drivers.length})</h3>
          <select
            value={statusFilter}
            onChange={(e) => {
              setSkip(0);
              setStatusFilter(e.target.value);
            }}
          >
            <option value="">All employment statuses</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="ON_LEAVE">ON_LEAVE</option>
            <option value="INACTIVE">INACTIVE</option>
            <option value="TERMINATED">TERMINATED</option>
          </select>
        </div>

        {loading ? (
          <p className="muted">Loading drivers...</p>
        ) : drivers.length === 0 ? (
          <p className="muted">No drivers found.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>License</th>
                  <th>Phone</th>
                  <th>Employment Status</th>
                  <th>Linked User</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {drivers.map((d) => (
                  <tr key={d.id}>
                    <td>{d.full_name}</td>
                    <td className="mono">{d.license_number}</td>
                    <td>{d.phone ?? "—"}</td>
                    <td>
                      <StatusBadge status={d.employment_status} />
                    </td>
                    <td>
                      {d.user_id ? (
                        <StatusBadge status="ACTIVE" />
                      ) : (
                        <span className="badge badge-warning">Unlinked (cannot dispatch)</span>
                      )}
                    </td>
                    <td>
                      <div className="actions-row">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(d)}>
                          Edit
                        </button>
                        {d.employment_status !== "INACTIVE" && d.employment_status !== "TERMINATED" && (
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            disabled={deactivatingId === d.id}
                            onClick={() => void handleDeactivate(d)}
                          >
                            {deactivatingId === d.id ? "Deactivating..." : "Deactivate"}
                          </button>
                        )}
                      </div>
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
          itemCount={drivers.length}
          onPageChange={setSkip}
        />
      </div>
    </div>
  );
}
