interface PaginationControlsProps {
  skip: number;
  pageSize: number;
  itemCount: number;
  onPageChange: (nextSkip: number) => void;
  alignEnd?: boolean;
}

export function PaginationControls({
  skip,
  pageSize,
  itemCount,
  onPageChange,
  alignEnd = false,
}: PaginationControlsProps) {
  return (
    <div
      className="actions-row"
      style={{
        marginTop: 12,
        ...(alignEnd ? { justifyContent: "flex-end" } : {}),
      }}
    >
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        disabled={skip === 0}
        onClick={() => onPageChange(Math.max(0, skip - pageSize))}
      >
        Previous
      </button>
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        disabled={itemCount < pageSize}
        onClick={() => onPageChange(skip + pageSize)}
      >
        Next
      </button>
    </div>
  );
}
