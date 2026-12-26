"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/hooks/useAuth";
export default function DashboardPage() {
 const router=useRouter(); const {isAuthenticated,isRestoring}=useAuth();
 useEffect(()=>{if(!isRestoring) router.replace(isAuthenticated?"/jarvis":"/auth");},[isAuthenticated,isRestoring,router]);
 return <main className="grid min-h-[100dvh] place-items-center bg-[#09090F] text-[#D8B76A]"><p className="font-mono text-[10px] tracking-[.22em]">OPENING PAMASMMA PRIME…</p></main>;
}
