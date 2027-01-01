import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { listCustomers } from "../../api/customers";
import { createShipment, listShipments } from "../../api/shipments";
import { PaginationControls } from "../../components/ui/PaginationControls";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Customer, Shipment, ShipmentStatus } from "../../types/api";
import { useAuth } from "../auth/AuthContext";

const PAGE_SIZE = 20;

export function ShipmentsPage() {
  const { user } = useAuth();
  const [shipments, setShipments] = useState<Shipment[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [customerFilter, setCustomerFilter] = useState("");
  const [refSearch, setRefSearch] = useState("");
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [customerId, setCustomerId] = useState("");
  const [referenceNumber, setReferenceNumber] = useState("");
  const [originAddress, setOriginAddress] = useState("");
  const [destinationAddress, setDestinationAddress] = useState("");
  const [weightKg, setWeightKg] = useState("");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const isManager = user?.role === "ADMIN" || user?.role === "DISPATCHER";

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await listShipments({
        skip,
        limit: PAGE_SIZE,
        status: statusFilter ? (statusFilter as ShipmentStatus) : undefined,
        customer_id: customerFilter || undefined,
        reference_number: refSearch.trim() || undefined,
      });
      setShipments(list);
      if (isManager) {
        const activeCustomers = await listCustomers({ limit: 100, is_active: true });
        setCustomers(activeCustomers);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load shipments.");
    } finally {
      setLoading(false);
    }
  }, [customerFilter, isManager, refSearch, skip, statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setSubmitting(true);
    try {
      await createShipment({
        customer_id: customerId,
        reference_number: referenceNumber,
        origin_address: originAddress,
        destination_address: destinationAddress,
        weight_kg: weightKg.trim() || null,
        description: description.trim() || null,
      });
      setReferenceNumber("");
      setOriginAddress("");
      setDestinationAddress("");
      setWeightKg("");
      setDescription("");
      setSuccess("Shipment created in CREATED status.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to create shipment.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">{isManager ? "Shipments" : "My Assigned Shipments"}</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      {isManager && (
        <div className="card">
          <h3>Create Shipment</h3>
          <form onSubmit={handleCreate} className="form-grid">
            <div className="field">
              <label htmlFor="s-cust">Customer</label>
              <select
                id="s-cust"
                value={customerId}
                onChange={(e) => setCustomerId(e.target.value)}
                required
              >
                <option value="">Select active customer...</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.company_name}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="s-ref">Reference Number</label>
              <input
                id="s-ref"
                value={referenceNumber}
                onChange={(e) => setReferenceNumber(e.target.value)}
                placeholder="SHP-1001"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="s-origin">Origin Address</label>
              <input
                id="s-origin"
                value={originAddress}
                onChange={(e) => setOriginAddress(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="s-dest">Destination Address</label>
              <input
                id="s-dest"
                value={destinationAddress}
                onChange={(e) => setDestinationAddress(e.target.value)}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="s-weight">Weight (kg, optional)</label>
              <input
                id="s-weight"
                type="number"
                step="0.01"
                min="0.01"
                value={weightKg}
                onChange={(e) => setWeightKg(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="s-desc">Description (optional)</label>
              <input
                id="s-desc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </div>
            <div className="field" style={{ justifyContent: "flex-end" }}>
              <button type="submit" className="btn btn-primary" disabled={submitting}>
                {submitting ? "Creating..." : "Create Shipment"}
              </button>
            </div>
          </form>
        </div>
      )}

      <div className="card">
        <div className="page-header" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Shipment List ({shipments.length})</h3>
          <div className="actions-row">
            <input
              placeholder="Search reference..."
              value={refSearch}
              onChange={(e) => {
                setSkip(0);
                setRefSearch(e.target.value);
              }}
            />
            {isManager && (
              <select
                aria-label="Filter by customer"
                value={customerFilter}
                onChange={(e) => {
                  setSkip(0);
                  setCustomerFilter(e.target.value);
                }}
              >
                <option value="">All customers</option>
                {customers.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.company_name}
                  </option>
                ))}
              </select>
            )}
            <select
              value={statusFilter}
              onChange={(e) => {
                setSkip(0);
                setStatusFilter(e.target.value);
              }}
            >
              <option value="">All statuses</option>
              <option value="CREATED">CREATED</option>
              <option value="READY_FOR_DISPATCH">READY_FOR_DISPATCH</option>
              <option value="ASSIGNED">ASSIGNED</option>
              <option value="PICKED_UP">PICKED_UP</option>
              <option value="IN_TRANSIT">IN_TRANSIT</option>
              <option value="OUT_FOR_DELIVERY">OUT_FOR_DELIVERY</option>
              <option value="DELIVERED">DELIVERED</option>
              <option value="DELIVERY_FAILED">DELIVERY_FAILED</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
          </div>
        </div>

        {loading ? (
          <p className="muted">Loading shipments...</p>
        ) : shipments.length === 0 ? (
          <p className="muted">No shipments found.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Reference</th>
                  <th>Status</th>
                  <th>Origin</th>
                  <th>Destination</th>
                  <th>Weight (kg)</th>
                  <th>Created</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {shipments.map((s) => (
                  <tr key={s.id}>
                    <td className="mono">{s.reference_number}</td>
                    <td>
                      <StatusBadge status={s.status} />
                    </td>
                    <td>{s.origin_address}</td>
                    <td>{s.destination_address}</td>
                    <td>{s.weight_kg ?? "—"}</td>
                    <td>{new Date(s.created_at).toLocaleString()}</td>
                    <td>
                      <Link to={`/shipments/${s.id}`} className="btn btn-secondary btn-sm">
                        Open
                      </Link>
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
          itemCount={shipments.length}
          onPageChange={setSkip}
          alignEnd
        />
      </div>
    </div>
  );
}
