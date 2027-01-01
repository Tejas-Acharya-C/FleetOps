import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { listExceptions, resolveException } from "../../api/exceptions";
import { getShipment, listShipments, retryShipment } from "../../api/shipments";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { ExceptionStatus, Shipment, ShipmentException } from "../../types/api";

export function ExceptionsPage() {
  const [exceptions, setExceptions] = useState<ShipmentException[]>([]);
  const [shipmentsById, setShipmentsById] = useState<Record<string, Shipment>>({});
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [notesById, setNotesById] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [busyExceptionId, setBusyExceptionId] = useState<string | null>(null);
  const [retryingShipmentId, setRetryingShipmentId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [exList, shipmentList] = await Promise.all([
        listExceptions({
          limit: 100,
          status: statusFilter ? (statusFilter as ExceptionStatus) : undefined,
        }),
        listShipments({ limit: 100 }),
      ]);
      const byId: Record<string, Shipment> = Object.fromEntries(
        shipmentList.map((s) => [s.id, s]),
      );
      const missingShipmentIds = Array.from(
        new Set(exList.map((ex) => ex.shipment_id).filter((id) => !(id in byId))),
      );
      if (missingShipmentIds.length > 0) {
        const fetched = await Promise.allSettled(
          missingShipmentIds.map((id) => getShipment(id)),
        );
        for (const result of fetched) {
          if (result.status === "fulfilled") {
            byId[result.value.id] = result.value;
          }
        }
      }
      setExceptions(exList);
      setShipmentsById(byId);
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
    setBusyExceptionId(ex.id);
    try {
      await resolveException(ex.id, notes);
      setSuccess(`Exception ${ex.id} resolved. You may now explicitly retry the shipment if eligible.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to resolve exception.");
    } finally {
      setBusyExceptionId(null);
    }
  }

  async function handleRetry(shipmentId: string) {
    setError(null);
    setSuccess(null);
    setRetryingShipmentId(shipmentId);
    try {
      await retryShipment(shipmentId);
      setSuccess("Shipment returned to READY_FOR_DISPATCH.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Retry failed.");
    } finally {
      setRetryingShipmentId(null);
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
                            disabled={busyExceptionId === ex.id}
                            onClick={() => void handleResolve(ex)}
                          >
                            {busyExceptionId === ex.id ? "Resolving..." : "Resolve"}
                          </button>
                        </div>
                      ) : (
                        <div className="actions-row">
                          <span className="muted">{ex.resolution_notes}</span>
                          {(() => {
                            const shipment = shipmentsById[ex.shipment_id];
                            const hasOpenForShipment = exceptions.some(
                              (other) => other.shipment_id === ex.shipment_id && other.status === "OPEN",
                            );
                            if (shipment?.status === "DELIVERY_FAILED" && !hasOpenForShipment) {
                              return (
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  disabled={retryingShipmentId === ex.shipment_id}
                                  onClick={() => void handleRetry(ex.shipment_id)}
                                >
                                  {retryingShipmentId === ex.shipment_id ? "Retrying..." : "Retry Shipment"}
                                </button>
                              );
                            }
                            return (
                              <span className="muted">
                                {hasOpenForShipment
                                  ? "(Open exception remains)"
                                  : shipment
                                    ? `(Shipment ${shipment.status})`
                                    : ""}
                              </span>
                            );
                          })()}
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
