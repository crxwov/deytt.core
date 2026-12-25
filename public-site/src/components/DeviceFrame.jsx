import React from 'react';

export function DesktopFrame({ image, title = 'deytt./connect · v0.11.118', version = 'x64 msi / portable' }) {
  return (
    <div className="relative rounded-3xl p-2.5 md:p-3 bg-gradient-to-b from-[#232830] via-[#1a1e24] to-[#111418] border border-[#252b33] shadow-[0_20px_60px_rgba(0,0,0,0.5)]">
      {/* Precision Chamfer Edge Inner Frame */}
      <div className="rounded-2xl overflow-hidden bg-[#111418] border border-[#252b33]">
        {/* Title Bar */}
        <div className="h-10 px-4 bg-[#1a1e24] border-b border-[#252b33] flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full bg-[rgba(242,244,247,0.16)]" />
            <span className="w-2.5 h-2.5 rounded-full bg-[rgba(242,244,247,0.16)]" />
            <span className="w-2.5 h-2.5 rounded-full bg-[rgba(242,244,247,0.16)]" />
            <span className="ml-2 text-xs font-mono text-[#8b94a3] truncate">{title}</span>
          </div>
          <div className="flex items-center gap-2 text-xs font-mono tabular-nums text-[#8b94a3]">
            <span className="w-1.5 h-1.5 rounded-full bg-[#3fcf82]" />
            <span className="hidden sm:inline">webgl-атлас активен</span>
          </div>
        </div>

        {/* Screen Content */}
        <div className="relative bg-[#111418]">
          <img
            src={image}
            alt={title}
            className="w-full h-auto block object-cover"
          />
          {/* Subtle Screen Sheen */}
          <div
            className="absolute inset-0 pointer-events-none opacity-30"
            style={{
              background: 'linear-gradient(135deg, rgba(255,255,255,0.03) 0%, transparent 45%, transparent 100%)'
            }}
          />
        </div>

        {/* Bottom Hardware Info Strip */}
        <div className="px-4 py-2.5 bg-[#161a20] border-t border-[#252b33] flex items-center justify-between text-xs font-mono text-[#8b94a3]">
          <span>архитектура: x64 (amd64) · wintun driver</span>
          <span className="text-[#38bdf8] font-medium">{version}</span>
        </div>
      </div>
    </div>
  );
}

export function MobileFrame({ image, title = 'deytt./connect android', version = 'universal apk' }) {
  return (
    <div className="relative mx-auto max-w-[340px] rounded-[40px] p-2.5 bg-gradient-to-b from-[#232830] via-[#1a1e24] to-[#111418] border border-[#252b33] shadow-[0_20px_60px_rgba(0,0,0,0.55)]">
      {/* Phone Screen Bezel */}
      <div className="relative rounded-[32px] overflow-hidden bg-[#111418] border border-[#252b33]">
        {/* Dynamic Island / Notch */}
        <div className="absolute top-2 left-1/2 -translate-x-1/2 z-20 w-24 h-4 rounded-full bg-[#111418] border border-[#252b33] flex items-center justify-end px-3">
          <span className="w-1.5 h-1.5 rounded-full bg-[#1a1e24]" />
        </div>

        {/* Screen Content */}
        <div className="relative pt-6 bg-[#111418]">
          <img
            src={image}
            alt={title}
            className="w-full h-auto block object-cover"
          />
          {/* Subtle Phone Screen Sheen */}
          <div
            className="absolute inset-0 pointer-events-none opacity-30"
            style={{
              background: 'linear-gradient(145deg, rgba(255,255,255,0.04) 0%, transparent 40%, transparent 100%)'
            }}
          />
        </div>

        {/* Bottom Home Indicator */}
        <div className="h-5 bg-[#161a20] flex items-center justify-center">
          <div className="w-24 h-1 rounded-full bg-[rgba(242,244,247,0.2)]" />
        </div>
      </div>
    </div>
  );
}
