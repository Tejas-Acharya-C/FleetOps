import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { listExceptions, resolveException } from "../../api/exceptions";
import { retryShipment } from "../../api/shipments";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { ExceptionStatus, ShipmentException } from "../../types/api";

export function ExceptionsPage() {
  const [exceptions, setExceptions] = useState<ShipmentException[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [notesById, setNotesById] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setExceptions(
        await listExceptions({
          limit: 100,
          status: statusFilter ? (statusFilter as ExceptionStatus) : undefined,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load exceptions.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleResolve(ex: ShipmentException) {
    const notes = (notesById[ex.id] ?? "").trim();
    if (!notes) {
      setError("Please enter resolution notes before resolving.");
      return;
    }
    setError(null);
    setSuccess(null);
    try {
      await resolveException(ex.id, notes);
      setSuccess(`Exception ${ex.id} resolved. You may now explicitly retry the shipment if eligible.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to resolve exception.");
    }
  }

  async function handleRetry(shipmentId: string) {
    setError(null);
    setSuccess(null);
    try {
      await retryShipment(shipmentId);
      setSuccess("Shipment returned to READY_FOR_DISPATCH.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Retry failed.");
    }
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Operational Exceptions</h1>
        <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
          <option value="">All statuses</option>
          <option value="OPEN">OPEN</option>
          <option value="RESOLVED">RESOLVED</option>
        </select>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        {loading ? (
          <p className="muted">Loading exceptions...</p>
        ) : exceptions.length === 0 ? (
          <p className="muted">No exceptions found.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Status</th>
                  <th>Type</th>
                  <th>Reason</th>
                  <th>Shipment</th>
                  <th>Created</th>
                  <th>Resolution</th>
                </tr>
              </thead>
              <tbody>
                {exceptions.map((ex) => (
                  <tr key={ex.id}>
                    <td>
                      <StatusBadge status={ex.status} />
                    </td>
                    <td>{ex.exception_type}</td>
                    <td>{ex.description ?? ex.reason}</td>
                    <td>
                      <Link to={`/shipments/${ex.shipment_id}`} className="mono">
                        {ex.shipment_id.slice(0, 8)}...
                      </Link>
                    </td>
                    <td>{new Date(ex.created_at).toLocaleString()}</td>
                    <td>
                      {ex.status === "OPEN" ? (
                        <div className="actions-row">
                          <input
                            placeholder="Resolution notes..."
                            value={notesById[ex.id] ?? ""}
                            onChange={(e) =>
                              setNotesById((prev) => ({ ...prev, [ex.id]: e.target.value }))
                            }
                          />
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => void handleResolve(ex)}
                          >
                            Resolve
                          </button>
                        </div>
                      ) : (
                        <div className="actions-row">
                          <span className="muted">{ex.resolution_notes}</span>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => void handleRetry(ex.shipment_id)}
                          >
                            Retry Shipment
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
