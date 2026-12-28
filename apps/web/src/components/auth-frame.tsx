import type { ReactNode } from "react";
import { BrandLockup } from "@/components/brand-mark";
import { Texture } from "@/components/texture";

/** Sign-in, register, password, invitation and email pages: the form on paper, the grain beside it. */
export function AuthFrame({ children }: { children: ReactNode }) {
  return (
    <div className="auth-split">
      <div className="auth-side" role="main">
        <BrandLockup />
        {children}
      </div>
      <div className="auth-art">
        <Texture tone="slate" sweepX={0.18} sweepY={0} />
        <p>Your Twin reads every candidate and shows you the evidence. You decide.</p>
      </div>
    </div>
  );
}
