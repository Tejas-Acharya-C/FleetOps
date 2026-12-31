export function StatusBadge({ status }: { status: string }) {
  let variant = "badge-neutral";
  if (
    status === "ACTIVE" ||
    status === "DELIVERED" ||
    status === "RESOLVED" ||
    status === "true"
  ) {
    variant = "badge-success";
  } else if (
    status === "READY_FOR_DISPATCH" ||
    status === "ASSIGNED" ||
    status === "PICKED_UP" ||
    status === "IN_TRANSIT" ||
    status === "OUT_FOR_DELIVERY"
  ) {
    variant = "badge-info";
  } else if (status === "ON_LEAVE" || status === "MAINTENANCE" || status === "OPEN") {
    variant = "badge-warning";
  } else if (
    status === "DELIVERY_FAILED" ||
    status === "CANCELLED" ||
    status === "TERMINATED" ||
    status === "OUT_OF_SERVICE" ||
    status === "INACTIVE" ||
    status === "false"
  ) {
    variant = "badge-danger";
  }

  return <span className={`badge ${variant}`}>{status}</span>;
}
