import * as React from "react"
import { cva } from "class-variance-authority"
import { cn } from "@/lib/utils"

const badgeVariants = cva(
  "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium font-mono tabular-nums transition-colors focus:outline-none focus:ring-2 focus:ring-[#38bdf8] focus:ring-offset-2",
  {
    variants: {
      variant: {
        default:
          "border-[#252b33] bg-[#232830] text-[#f2f4f7]",
        secondary:
          "border-transparent bg-[#232830]/60 text-[#8b94a3]",
        destructive:
          "border-[#ff5f68]/30 bg-[#ff5f68]/10 text-[#ff5f68]",
        outline:
          "border-[#252b33] text-[#8b94a3] bg-transparent",
        cyan:
          "border-[#38bdf8]/30 bg-[#38bdf8]/10 text-[#38bdf8]",
        emerald:
          "border-[#3fcf82]/30 bg-[#3fcf82]/10 text-[#3fcf82]",
        amber:
          "border-[#f5c04a]/30 bg-[#f5c04a]/10 text-[#f5c04a]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)

function Badge({ className, variant, ...props }) {
  return (
    <div data-cabinet-badge="" className={cn(badgeVariants({ variant }), className)} {...props} />
  )
}

export { Badge, badgeVariants }
