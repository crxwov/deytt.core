import SignalArt from './SignalArt';
import React from 'react';
import { motion } from 'framer-motion';
import { EASE_OUT } from '../data/siteData';

export default function PageHero({
  scene,
  illustration,
  title,
  description,
  mobileDescription,
  children,
  compact = false,
}) {
  return (
    <section
      className={`relative bg-[#111418] overflow-hidden border-b border-[#252b33] ${
        compact ? 'lg:min-h-[430px]' : illustration ? 'lg:min-h-[660px]' : 'lg:min-h-[620px]'
      } flex flex-col lg:flex-row items-center`}
    >
      {illustration ?? <SignalArt scene={scene} />}

      <div className={`relative z-10 max-w-[1200px] mx-auto w-full px-5 sm:px-6 pb-9 ${compact ? 'lg:py-20' : 'lg:py-28'}`}>
        <motion.div
          initial={{ opacity: 0, transform: 'translateY(10px)' }}
          animate={{ opacity: 1, transform: 'translateY(0px)' }}
          transition={{ duration: 0.36, ease: EASE_OUT }}
          className="max-w-[620px] max-lg:mx-auto lg:max-w-[50%] space-y-4 lg:space-y-6"
        >
          <h1 className="font-sans text-[clamp(28px,8.6vw,38px)] max-lg:text-balance sm:text-[48px] md:text-[56px] font-medium tracking-[-0.025em] leading-[1.08] text-[#f2f4f7] lowercase">
            {title}
          </h1>

          {description && (
            <p className="text-[15px] sm:text-[18px] leading-[1.55] lg:leading-[1.6] text-[#aab4c1] lg:text-[#8b94a3] max-w-[34rem]">
              {mobileDescription ? <>
                <span className="sm:hidden">{mobileDescription}</span>
                <span className="hidden sm:inline">{description}</span>
              </> : description}
            </p>
          )}

          {children && <div className="pt-2">{children}</div>}
        </motion.div>
      </div>
    </section>
  );
}
