import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva } from "class-variance-authority"
import { cn } from "@/lib/utils"

const buttonVariants = cva(
  "inline-flex items-center justify-center whitespace-nowrap rounded-xl text-sm font-medium transition-[background-color,border-color,color,transform] duration-[160ms] ease-[cubic-bezier(0.23,1,0.32,1)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38bdf8] focus-visible:ring-offset-2 focus-visible:ring-offset-[#111418] disabled:pointer-events-none disabled:opacity-50 active:scale-[0.98]",
  {
    variants: {
      variant: {
        default:
          "bg-[#f2f4f7] text-[#111418] hover:bg-white shadow-[0_2px_8px_rgba(0,0,0,0.12)]",
        accent:
          "bg-[#38bdf8] text-[#111418] hover:bg-[#5ccbfa] shadow-[0_2px_12px_rgba(56,189,248,0.25)]",
        destructive:
          "bg-[#ff5f68] text-white hover:bg-[#ff757d]",
        outline:
          "border border-[#252b33] bg-[#1a1e24] text-[#f2f4f7] hover:bg-[#232830] hover:border-[rgba(242,244,247,0.15)]",
        secondary:
          "bg-[#232830] text-[#f2f4f7] hover:bg-[#2d333e]",
        ghost:
          "text-[#8b94a3] hover:text-[#f2f4f7] hover:bg-[#232830]/60",
        link:
          "text-[#38bdf8] underline-offset-4 hover:underline",
      },
      size: {
        default: "h-10 px-4 py-2",
        sm: "h-8 rounded-lg px-3 text-xs",
        lg: "h-11 rounded-xl px-5 text-sm",
        xl: "h-12 rounded-xl px-6 text-[15px]",
        icon: "h-9 w-9",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
)

const Button = React.forwardRef(({ className, variant, size, asChild = false, ...props }, ref) => {
  const Comp = asChild ? Slot : "button"
  return (
    <Comp
      className={cn(buttonVariants({ variant, size, className }))}
      ref={ref}
      data-variant={variant || "default"}
      {...props}
    />
  )
})
Button.displayName = "Button"

export { Button, buttonVariants }
