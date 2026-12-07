"use client";

type LcsOp<T> = {
  kind: "equal" | "del" | "add";
  item: T;
};

type WordOp = {
  kind: "equal" | "del" | "add";
  text: string;
};

type SplitSide = {
  lineNo: number;
  kind: "equal" | "del" | "add" | "modify";
  text: string;
  wordOps?: WordOp[];
};

type SplitRow = {
  left: SplitSide | null;
  right: SplitSide | null;
};

function computeLcsDiff<T>(a: T[], b: T[]): LcsOp<T>[] {
  const m = a.length;
  const n = b.length;

  if (m === 0 && n === 0) return [];
  if (m === 0) return b.map((item) => ({ kind: "add", item }));
  if (n === 0) return a.map((item) => ({ kind: "del", item }));
  if (m * n > 250_000) {
    return [
      ...a.map((item): LcsOp<T> => ({ kind: "del", item })),
      ...b.map((item): LcsOp<T> => ({ kind: "add", item })),
    ];
  }

  const cols = n + 1;
  const dp = new Int32Array((m + 1) * cols);
  for (let i = m - 1; i >= 0; i--) {
    const row = i * cols;
    const nextRow = (i + 1) * cols;
    for (let j = n - 1; j >= 0; j--) {
      if (a[i] === b[j]) {
        dp[row + j] = dp[nextRow + j + 1] + 1;
      } else {
        const down = dp[nextRow + j];
        const right = dp[row + j + 1];
        dp[row + j] = down >= right ? down : right;
      }
    }
  }

  const ops: LcsOp<T>[] = [];
  let i = 0;
  let j = 0;
  while (i < m && j < n) {
    if (a[i] === b[j]) {
      ops.push({ kind: "equal", item: a[i] });
      i++;
      j++;
    } else if (dp[(i + 1) * cols + j] >= dp[i * cols + j + 1]) {
      ops.push({ kind: "del", item: a[i] });
      i++;
    } else {
      ops.push({ kind: "add", item: b[j] });
      j++;
    }
  }
  while (i < m) {
    ops.push({ kind: "del", item: a[i] });
    i++;
  }
  while (j < n) {
    ops.push({ kind: "add", item: b[j] });
    j++;
  }
  return ops;
}

function tokenize(text: string): string[] {
  return text.split(/(\s+)/).filter((t) => t.length > 0);
}

function computeWordDiff(leftText: string, rightText: string): WordOp[] {
  const rawOps = computeLcsDiff(tokenize(leftText), tokenize(rightText));
  const merged: WordOp[] = [];
  for (const op of rawOps) {
    const prev = merged[merged.length - 1];
    if (prev && prev.kind === op.kind) {
      prev.text += op.item;
    } else {
      merged.push({ kind: op.kind, text: op.item });
    }
  }
  return merged;
}

function buildSplitRows(initial: string, suggested: string): SplitRow[] {
  const leftLines = initial.split("\n");
  const rightLines = suggested.split("\n");
  const lineOps = computeLcsDiff(leftLines, rightLines);

  const rows: SplitRow[] = [];
  let leftNo = 1;
  let rightNo = 1;
  let idx = 0;

  while (idx < lineOps.length) {
    const op = lineOps[idx];
    if (op.kind === "equal") {
      rows.push({
        left: { lineNo: leftNo++, kind: "equal", text: op.item },
        right: { lineNo: rightNo++, kind: "equal", text: op.item },
      });
      idx++;
      continue;
    }

    const dels: string[] = [];
    const adds: string[] = [];
    while (idx < lineOps.length && lineOps[idx].kind !== "equal") {
      if (lineOps[idx].kind === "del") dels.push(lineOps[idx].item);
      else adds.push(lineOps[idx].item);
      idx++;
    }

    const count = Math.max(dels.length, adds.length);
    for (let k = 0; k < count; k++) {
      const hasLeft = k < dels.length;
      const hasRight = k < adds.length;
      if (hasLeft && hasRight) {
        const wordOps = computeWordDiff(dels[k], adds[k]);
        rows.push({
          left: { lineNo: leftNo++, kind: "modify", text: dels[k], wordOps },
          right: { lineNo: rightNo++, kind: "modify", text: adds[k], wordOps },
        });
      } else if (hasLeft) {
        rows.push({
          left: { lineNo: leftNo++, kind: "del", text: dels[k] },
          right: null,
        });
      } else {
        rows.push({
          left: null,
          right: { lineNo: rightNo++, kind: "add", text: adds[k] },
        });
      }
    }
  }

  return rows;
}

function countNonWhitespaceWords(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

function DiffCell({
  side,
  sideRole,
  borderRight,
}: {
  side: SplitSide | null;
  sideRole: "left" | "right";
  borderRight?: boolean;
}) {
  const borderClass = borderRight ? "md:border-r" : "";
  if (!side) {
    return <div className={`min-h-[1.5rem] bg-muted/30 ${borderClass}`} />;
  }

  const isDel = sideRole === "left" && (side.kind === "del" || side.kind === "modify");
  const isAdd = sideRole === "right" && (side.kind === "add" || side.kind === "modify");
  const rowBg = isDel ? "bg-danger-soft/60" : isAdd ? "bg-ok-soft/60" : "";
  const marker = isDel ? "-" : isAdd ? "+" : "";
  const markerColor = isDel ? "text-danger" : isAdd ? "text-ok" : "";

  const renderContent = () => {
    if (side.kind === "modify" && side.wordOps) {
      const targetKind = sideRole === "left" ? "del" : "add";
      const highlightClass =
        sideRole === "left"
          ? "rounded-xs bg-danger/20 text-danger"
          : "rounded-xs bg-ok/20 text-ok";
      return side.wordOps
        .filter((op) => op.kind === "equal" || op.kind === targetKind)
        .map((op, i) =>
          op.kind === targetKind ? (
            <span key={i} className={highlightClass}>
              {op.text}
            </span>
          ) : (
            <span key={i}>{op.text}</span>
          ),
        );
    }
    if (side.kind === "del") {
      return <span className="text-danger">{side.text || " "}</span>;
    }
    if (side.kind === "add") {
      return <span className="text-ok">{side.text || " "}</span>;
    }
    return <span>{side.text || " "}</span>;
  };

  return (
    <div className={`flex items-stretch ${rowBg} ${borderClass}`}>
      <span className="w-7 shrink-0 select-none py-1 pr-1.5 text-right text-[11px] text-muted-foreground tabular-nums">
        {side.lineNo}
      </span>
      <span className={`w-4 shrink-0 select-none py-1 text-center font-semibold ${markerColor}`}>
        {marker}
      </span>
      <div className="min-w-0 flex-1 whitespace-pre-wrap break-words py-1 pr-2">
        {renderContent()}
      </div>
    </div>
  );
}

/** GitHub/VS Code–style side-by-side split diff comparing initial and suggested descriptions. */
export function DescriptionDiff({
  initial,
  suggested,
}: {
  initial: string;
  suggested: string;
}) {
  const rows = buildSplitRows(initial, suggested);
  const unchanged = initial === suggested;

  let removedWords = 0;
  let addedWords = 0;
  for (const row of rows) {
    if (row.left) {
      if (row.left.kind === "del") {
        removedWords += countNonWhitespaceWords(row.left.text);
      } else if (row.left.kind === "modify" && row.left.wordOps) {
        for (const op of row.left.wordOps) {
          if (op.kind === "del") removedWords += countNonWhitespaceWords(op.text);
        }
      }
    }
    if (row.right) {
      if (row.right.kind === "add") {
        addedWords += countNonWhitespaceWords(row.right.text);
      } else if (row.right.kind === "modify" && row.right.wordOps) {
        for (const op of row.right.wordOps) {
          if (op.kind === "add") addedWords += countNonWhitespaceWords(op.text);
        }
      }
    }
  }

  return (
    <div className="overflow-hidden rounded-md border">
      <div className="grid grid-cols-1 border-b bg-muted/40 md:grid-cols-2">
        <div className="flex items-center justify-between px-3 py-1.5 md:border-r">
          <span className="text-xs font-medium text-muted-foreground">
            Initial &quot;What it covers&quot;
          </span>
          {removedWords > 0 && (
            <span className="text-xs font-medium text-danger tabular-nums">
              -{removedWords}
            </span>
          )}
        </div>
        <div className="flex items-center justify-between px-3 py-1.5">
          <span className="text-xs font-medium text-muted-foreground">
            Suggested &quot;What it covers&quot;
          </span>
          {unchanged ? (
            <span className="text-xs text-muted-foreground">No changes</span>
          ) : (
            addedWords > 0 && (
              <span className="text-xs font-medium text-ok tabular-nums">
                +{addedWords}
              </span>
            )
          )}
        </div>
      </div>

      <div className="divide-y divide-border/50 font-mono text-xs leading-relaxed">
        {rows.map((row, idx) => (
          <div key={idx} className="grid grid-cols-1 md:grid-cols-2">
            <DiffCell side={row.left} sideRole="left" borderRight />
            <DiffCell side={row.right} sideRole="right" />
          </div>
        ))}
      </div>
    </div>
  );
}
