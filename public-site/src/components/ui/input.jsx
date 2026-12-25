import * as React from "react"
import { cn } from "@/lib/utils"

const Input = React.forwardRef(({ className, type, ...props }, ref) => {
  return (
    <input
      type={type}
      className={cn(
        "flex h-10 w-full rounded-xl border border-[#252b33] bg-[#1a1e24] px-3.5 py-2 text-sm text-[#f2f4f7] ring-offset-[#111418] file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-[#646c7a] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38bdf8] focus-visible:border-[#38bdf8] disabled:cursor-not-allowed disabled:opacity-50 transition-[border-color,background-color] duration-150",
        className
      )}
      ref={ref}
      {...props}
    />
  )
})
Input.displayName = "Input"

export { Input }
