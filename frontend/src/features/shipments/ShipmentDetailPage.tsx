import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import { listExceptions } from "../../api/exceptions";
import {
  cancelShipment,
  getShipment,
  listShipmentAssignments,
  listShipmentEvents,
  markReadyForDispatch,
  releaseShipment,
  retryShipment,
  submitTracking,
  updateShipment,
} from "../../api/shipments";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type {
  Assignment,
  Shipment,
  ShipmentEvent,
  ShipmentException,
  ShipmentStatus,
  TrackingEventType,
} from "../../types/api";
import { useAuth } from "../auth/AuthContext";

function getAllowedDriverEvents(status: ShipmentStatus): TrackingEventType[] {
  switch (status) {
    case "ASSIGNED":
      return ["PICKED_UP"];
    case "PICKED_UP":
      return ["IN_TRANSIT", "DELIVERY_FAILED"];
    case "IN_TRANSIT":
      return ["OUT_FOR_DELIVERY", "DELIVERY_FAILED"];
    case "OUT_FOR_DELIVERY":
      return ["DELIVERED", "DELIVERY_FAILED"];
    default:
      return [];
  }
}

export function ShipmentDetailPage() {
  const { shipmentId } = useParams<{ shipmentId: string }>();
  const { user } = useAuth();
  const [shipment, setShipment] = useState<Shipment | null>(null);
  const [assignments, setAssignments] = useState<Assignment[]>([]);
  const [events, setEvents] = useState<ShipmentEvent[]>([]);
  const [shipmentExceptions, setShipmentExceptions] = useState<ShipmentException[]>([]);
  const [terminalResult, setTerminalResult] = useState<{
    eventType: "DELIVERED" | "DELIVERY_FAILED";
    referenceNumber: string;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Edit state (ADMIN/DISPATCHER)
  const [editOrigin, setEditOrigin] = useState("");
  const [editDest, setEditDest] = useState("");
  const [editWeight, setEditWeight] = useState("");
  const [editDesc, setEditDesc] = useState("");

  // Driver tracking state
  const [trackingType, setTrackingType] = useState<TrackingEventType>("PICKED_UP");
  const [trackingDesc, setTrackingDesc] = useState("");
  const [pendingTracking, setPendingTracking] = useState<{
    shipmentId: string;
    eventType: TrackingEventType;
    description: string;
    eventTimestamp: string;
    idempotencyKey: string;
  } | null>(null);

  const isManager = user?.role === "ADMIN" || user?.role === "DISPATCHER";

  const loadAll = useCallback(async () => {
    if (!shipmentId) return;
    setLoading(true);
    setError(null);
    try {
      const [s, a, ev, exList] = await Promise.all([
        getShipment(shipmentId),
        listShipmentAssignments(shipmentId),
        listShipmentEvents(shipmentId),
        isManager ? listExceptions({ shipment_id: shipmentId, limit: 100 }) : Promise.resolve([]),
      ]);
      setShipment(s);
      setAssignments(a);
      setEvents(ev);
      setShipmentExceptions(exList);
      setEditOrigin(s.origin_address);
      setEditDest(s.destination_address);
      setEditWeight(s.weight_kg ?? "");
      setEditDesc(s.description ?? "");

      const allowed = getAllowedDriverEvents(s.status);
      if (allowed.length > 0) {
        setTrackingType(allowed[0]);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load shipment details.");
    } finally {
      setLoading(false);
    }
  }, [isManager, shipmentId]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function runAction(fn: () => Promise<unknown>, okMessage: string) {
    setError(null);
    setSuccess(null);
    setBusy(true);
    try {
      await fn();
      setSuccess(okMessage);
      await loadAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Operation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveEdit(e: FormEvent) {
    e.preventDefault();
    if (!shipment) return;
    await runAction(
      () =>
        updateShipment(shipment.id, {
          origin_address: editOrigin,
          destination_address: editDest,
          weight_kg: editWeight.trim() || null,
          description: editDesc.trim() || null,
        }),
      "Shipment details updated.",
    );
  }

  async function handleTrackingSubmit(e: FormEvent) {
    e.preventDefault();
    if (!shipment || busy) return;
    const normalizedDesc = trackingDesc.trim();
    if (trackingType === "DELIVERY_FAILED" && !normalizedDesc) {
      setError("A failure description is required when reporting DELIVERY_FAILED.");
      return;
    }

    const isSameLogicalSubmission =
      pendingTracking !== null &&
      pendingTracking.shipmentId === shipment.id &&
      pendingTracking.eventType === trackingType &&
      pendingTracking.description === normalizedDesc;

    const submission = isSameLogicalSubmission
      ? pendingTracking
      : {
          shipmentId: shipment.id,
          eventType: trackingType,
          description: normalizedDesc,
          eventTimestamp: new Date().toISOString(),
          idempotencyKey:
            typeof crypto !== "undefined" && "randomUUID" in crypto
              ? crypto.randomUUID()
              : `${Date.now()}-${Math.random().toString(36).slice(2)}`,
        };

    if (!isSameLogicalSubmission) {
      setPendingTracking(submission);
    }

    setError(null);
    setSuccess(null);
    setBusy(true);
    try {
      await submitTracking(shipment.id, {
        event_type: submission.eventType,
        event_timestamp: submission.eventTimestamp,
        description: submission.description || null,
        idempotency_key: submission.idempotencyKey,
      });
      setPendingTracking(null);
      setTrackingDesc("");
      if (
        (submission.eventType === "DELIVERED" ||
          submission.eventType === "DELIVERY_FAILED") &&
        !isManager
      ) {
        setTerminalResult({
          eventType: submission.eventType,
          referenceNumber: shipment.reference_number,
        });
        setShipment(null);
        setAssignments([]);
        setEvents([]);
      } else {
        setSuccess(`Recorded ${submission.eventType} update.`);
        await loadAll();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Operation failed.");
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return <div className="card">Loading shipment...</div>;
  }

  if (terminalResult) {
    return (
      <div className="card">
        <div className="alert alert-success">
          Recorded {terminalResult.eventType} for shipment{" "}
          <span className="mono">{terminalResult.referenceNumber}</span>. Your active assignment has
          been released.
        </div>
        <div className="actions-row" style={{ marginTop: 14 }}>
          <Link to="/shipments" className="btn btn-primary">
            Back to My Shipments
          </Link>
          <Link to="/dashboard" className="btn btn-secondary">
            Go to Dashboard
          </Link>
        </div>
      </div>
    );
  }

  if (!shipment) {
    return (
      <div className="card">
        <div className="alert alert-error">{error ?? "Shipment not found."}</div>
        <Link to="/shipments" className="btn btn-secondary">
          Back to Shipments
        </Link>
      </div>
    );
  }

  const allowedDriverEvents = getAllowedDriverEvents(shipment.status);
  const canEdit =
    isManager &&
    ["CREATED", "READY_FOR_DISPATCH", "ASSIGNED"].includes(shipment.status);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">
            Shipment <span className="mono">{shipment.reference_number}</span>
          </h1>
          <div style={{ marginTop: 6 }}>
            <StatusBadge status={shipment.status} />
          </div>
        </div>
        <Link to="/shipments" className="btn btn-secondary">
          Back to Shipments
        </Link>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        <h3>Shipment Details</h3>
        <p>
          <strong>Origin:</strong> {shipment.origin_address}
        </p>
        <p>
          <strong>Destination:</strong> {shipment.destination_address}
        </p>
        <p>
          <strong>Weight:</strong> {shipment.weight_kg ? `${shipment.weight_kg} kg` : "Not specified"}
        </p>
        <p>
          <strong>Description:</strong> {shipment.description ?? "—"}
        </p>

        {isManager && (
          <div className="actions-row" style={{ marginTop: 14 }}>
            {shipment.status === "CREATED" && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() =>
                  void runAction(
                    () => markReadyForDispatch(shipment.id),
                    "Shipment marked READY_FOR_DISPATCH.",
                  )
                }
              >
                Mark Ready for Dispatch
              </button>
            )}
            {shipment.status === "READY_FOR_DISPATCH" && (
              <Link to="/dispatch" className="btn btn-primary">
                Assign in Dispatch
              </Link>
            )}
            {shipment.status === "ASSIGNED" && (
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busy}
                onClick={() => {
                  if (window.confirm("Release the active assignment and return to READY_FOR_DISPATCH?")) {
                    void runAction(
                      () => releaseShipment(shipment.id, "Released from shipment detail"),
                      "Active assignment released.",
                    );
                  }
                }}
              >
                Release Assignment
              </button>
            )}
            {shipment.status === "DELIVERY_FAILED" && (() => {
              const hasOpenException = shipmentExceptions.some((ex) => ex.status === "OPEN");
              return (
                <>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy || hasOpenException}
                    onClick={() =>
                      void runAction(
                        () => retryShipment(shipment.id),
                        "Shipment returned to READY_FOR_DISPATCH for retry.",
                      )
                    }
                  >
                    Retry Shipment
                  </button>
                  {hasOpenException && (
                    <Link to="/exceptions" className="btn btn-secondary">
                      Resolve Open Exception First
                    </Link>
                  )}
                </>
              );
            })()}
            {["CREATED", "READY_FOR_DISPATCH", "ASSIGNED"].includes(shipment.status) && (
              <button
                type="button"
                className="btn btn-danger"
                disabled={busy}
                onClick={() => {
                  if (window.confirm("Cancel this shipment? Active assignments will be released.")) {
                    void runAction(
                      () => cancelShipment(shipment.id, "Cancelled by user"),
                      "Shipment cancelled.",
                    );
                  }
                }}
              >
                Cancel Shipment
              </button>
            )}
          </div>
        )}
      </div>

      {canEdit && (
        <div className="card">
          <h3>Edit Shipment Details</h3>
          <form onSubmit={handleSaveEdit} className="form-grid">
            <div className="field">
              <label htmlFor="ed-origin">Origin Address</label>
              <input id="ed-origin" value={editOrigin} onChange={(e) => setEditOrigin(e.target.value)} required />
            </div>
            <div className="field">
              <label htmlFor="ed-dest">Destination Address</label>
              <input id="ed-dest" value={editDest} onChange={(e) => setEditDest(e.target.value)} required />
            </div>
            <div className="field">
              <label htmlFor="ed-weight">Weight (kg)</label>
              <input
                id="ed-weight"
                type="number"
                step="0.01"
                min="0.01"
                value={editWeight}
                onChange={(e) => setEditWeight(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="ed-desc">Description</label>
              <input id="ed-desc" value={editDesc} onChange={(e) => setEditDesc(e.target.value)} />
            </div>
            <div className="field" style={{ justifyContent: "flex-end" }}>
              <button type="submit" className="btn btn-secondary" disabled={busy}>
                Save Changes
              </button>
            </div>
          </form>
        </div>
      )}

      {user?.role === "DRIVER" && allowedDriverEvents.length > 0 && (
        <div className="card">
          <h3>Update Delivery Progress</h3>
          <form onSubmit={handleTrackingSubmit} className="form-grid">
            <div className="field">
              <label htmlFor="trk-type">Next Milestone</label>
              <select
                id="trk-type"
                value={trackingType}
                onChange={(e) => setTrackingType(e.target.value as TrackingEventType)}
              >
                {allowedDriverEvents.map((evType) => (
                  <option key={evType} value={evType}>
                    {evType}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="trk-desc">
                Notes {trackingType === "DELIVERY_FAILED" ? "(required for failure)" : "(optional)"}
              </label>
              <input
                id="trk-desc"
                value={trackingDesc}
                onChange={(e) => setTrackingDesc(e.target.value)}
                required={trackingType === "DELIVERY_FAILED"}
              />
            </div>
            <div className="field" style={{ justifyContent: "flex-end" }}>
              <button type="submit" className="btn btn-primary" disabled={busy}>
                {busy ? "Submitting..." : "Submit Tracking Update"}
              </button>
            </div>
          </form>
        </div>
      )}

      <div className="card">
        <h3>Tracking & Lifecycle Events ({events.length})</h3>
        {events.length === 0 ? (
          <p className="muted">No events recorded.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Event</th>
                  <th>Event Time</th>
                  <th>Server Received Time</th>
                  <th>Description</th>
                </tr>
              </thead>
              <tbody>
                {events.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      <StatusBadge status={ev.event_type} />
                    </td>
                    <td>{new Date(ev.event_timestamp).toLocaleString()}</td>
                    <td>{new Date(ev.received_at).toLocaleString()}</td>
                    <td>{ev.description ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card">
        <h3>Assignment History ({assignments.length})</h3>
        {assignments.length === 0 ? (
          <p className="muted">No assignments recorded yet.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Driver ID</th>
                  <th>Vehicle ID</th>
                  <th>Assigned At</th>
                  <th>Released At</th>
                  <th>Release Reason</th>
                </tr>
              </thead>
              <tbody>
                {assignments.map((a) => (
                  <tr key={a.id}>
                    <td className="mono">{a.driver_id}</td>
                    <td className="mono">{a.vehicle_id}</td>
                    <td>{new Date(a.assigned_at).toLocaleString()}</td>
                    <td>{a.released_at ? new Date(a.released_at).toLocaleString() : "Active"}</td>
                    <td>{a.release_reason ?? "—"}</td>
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
