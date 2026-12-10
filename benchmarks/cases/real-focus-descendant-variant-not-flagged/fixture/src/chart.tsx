export function ChartContainer({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "flex aspect-video text-xs [&_.recharts-layer]:outline-none [&_.recharts-surface]:outline-none",
        className,
      )}
    />
  )
}
