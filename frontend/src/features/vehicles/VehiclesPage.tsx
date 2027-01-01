import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { createVehicle, deactivateVehicle, listVehicles, updateVehicle } from "../../api/vehicles";
import { PaginationControls } from "../../components/ui/PaginationControls";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Vehicle, VehicleOperationalStatus } from "../../types/api";

const PAGE_SIZE = 20;

export function VehiclesPage() {
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [regNumber, setRegNumber] = useState("");
  const [make, setMake] = useState("");
  const [model, setModel] = useState("");
  const [year, setYear] = useState("");
  const [capacityKg, setCapacityKg] = useState("");
  const [opStatus, setOpStatus] = useState<VehicleOperationalStatus>("ACTIVE");
  const [deactivatingId, setDeactivatingId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setVehicles(
        await listVehicles({
          skip,
          limit: PAGE_SIZE,
          operational_status: statusFilter ? (statusFilter as VehicleOperationalStatus) : undefined,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load vehicles.");
    } finally {
      setLoading(false);
    }
  }, [skip, statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function resetForm() {
    setEditingId(null);
    setRegNumber("");
    setMake("");
    setModel("");
    setYear("");
    setCapacityKg("");
    setOpStatus("ACTIVE");
  }

  function startEdit(v: Vehicle) {
    setEditingId(v.id);
    setRegNumber(v.registration_number);
    setMake(v.make ?? "");
    setModel(v.model ?? "");
    setYear(v.year ? String(v.year) : "");
    setCapacityKg(v.capacity_kg ?? "");
    setOpStatus(v.operational_status);
  }

  const currentYear = new Date().getFullYear();

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    if (year.trim()) {
      const parsedYear = Number(year);
      if (!Number.isInteger(parsedYear) || parsedYear < 1950 || parsedYear > currentYear) {
        setError(`Vehicle year must be between 1950 and ${currentYear}.`);
        return;
      }
    }
    if (capacityKg.trim()) {
      const cap = Number(capacityKg);
      if (!Number.isFinite(cap) || cap <= 0 || cap > 99999999.99) {
        setError("Capacity must be greater than 0 and at most 99999999.99 kg.");
        return;
      }
    }
    setSubmitting(true);
    try {
      const payload = {
        registration_number: regNumber,
        make: make.trim() || null,
        model: model.trim() || null,
        year: year ? Number(year) : null,
        capacity_kg: capacityKg.trim() || null,
        operational_status: opStatus,
      };
      if (editingId) {
        await updateVehicle(editingId, payload);
        setSuccess("Vehicle updated.");
      } else {
        await createVehicle(payload);
        setSuccess("Vehicle created.");
      }
      resetForm();
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to save vehicle.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDeactivate(v: Vehicle) {
    if (!window.confirm(`Mark vehicle ${v.registration_number} OUT_OF_SERVICE?`)) return;
    setError(null);
    setSuccess(null);
    setDeactivatingId(v.id);
    try {
      await deactivateVehicle(v.id);
      setSuccess(`Vehicle ${v.registration_number} marked OUT_OF_SERVICE.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to deactivate vehicle.");
    } finally {
      setDeactivatingId(null);
    }
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Vehicles</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        <h3>{editingId ? "Edit Vehicle" : "Add Vehicle"}</h3>
        <form onSubmit={handleSubmit} className="form-grid">
          <div className="field">
            <label htmlFor="v-reg">Registration Number</label>
            <input id="v-reg" value={regNumber} onChange={(e) => setRegNumber(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="v-make">Make</label>
            <input id="v-make" value={make} onChange={(e) => setMake(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="v-model">Model</label>
            <input id="v-model" value={model} onChange={(e) => setModel(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="v-year">Year</label>
            <input
              id="v-year"
              type="number"
              min={1950}
              max={currentYear}
              value={year}
              onChange={(e) => setYear(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="v-cap">Capacity (kg)</label>
            <input
              id="v-cap"
              type="number"
              step="0.01"
              min="0.01"
              value={capacityKg}
              onChange={(e) => setCapacityKg(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="v-status">Operational Status</label>
            <select
              id="v-status"
              value={opStatus}
              onChange={(e) => setOpStatus(e.target.value as VehicleOperationalStatus)}
            >
              <option value="ACTIVE">ACTIVE</option>
              <option value="MAINTENANCE">MAINTENANCE</option>
              <option value="OUT_OF_SERVICE">OUT_OF_SERVICE</option>
            </select>
          </div>
          <div className="actions-row" style={{ alignItems: "flex-end" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Saving..." : editingId ? "Update Vehicle" : "Create Vehicle"}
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
          <h3 style={{ margin: 0 }}>Fleet Vehicles ({vehicles.length})</h3>
          <select
            value={statusFilter}
            onChange={(e) => {
              setSkip(0);
              setStatusFilter(e.target.value);
            }}
          >
            <option value="">All operational statuses</option>
            <option value="ACTIVE">ACTIVE</option>
            <option value="MAINTENANCE">MAINTENANCE</option>
            <option value="OUT_OF_SERVICE">OUT_OF_SERVICE</option>
          </select>
        </div>

        {loading ? (
          <p className="muted">Loading vehicles...</p>
        ) : vehicles.length === 0 ? (
          <p className="muted">No vehicles found.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Registration</th>
                  <th>Make / Model</th>
                  <th>Year</th>
                  <th>Capacity (kg)</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {vehicles.map((v) => (
                  <tr key={v.id}>
                    <td className="mono">{v.registration_number}</td>
                    <td>{[v.make, v.model].filter(Boolean).join(" ") || "—"}</td>
                    <td>{v.year ?? "—"}</td>
                    <td>{v.capacity_kg ?? "—"}</td>
                    <td>
                      <StatusBadge status={v.operational_status} />
                    </td>
                    <td>
                      <div className="actions-row">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(v)}>
                          Edit
                        </button>
                        {v.operational_status !== "OUT_OF_SERVICE" && (
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            disabled={deactivatingId === v.id}
                            onClick={() => void handleDeactivate(v)}
                          >
                            {deactivatingId === v.id ? "Deactivating..." : "Deactivate"}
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
          itemCount={vehicles.length}
          onPageChange={setSkip}
        />
      </div>
    </div>
  );
}
