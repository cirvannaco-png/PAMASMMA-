"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";
import { useAuth } from "@/hooks/useAuth";
import { images } from "@/lib/api";

type Asset={id:string;filename:string;mime_type:string;prompt:string;created_at:string};
type Kit={id:string;name:string;palette:string[];approved:boolean};
export default function ImageStudioPage(){
 const router=useRouter(); const {isAuthenticated,isRestoring}=useAuth();
 const [prompt,setPrompt]=useState(""); const [assets,setAssets]=useState<Asset[]>([]);
 const [kits,setKits]=useState<Kit[]>([]); const [kit,setKit]=useState(""); const [source,setSource]=useState("");
 const [pending,setPending]=useState(""); const [busy,setBusy]=useState(false);
 const [capability,setCapability]=useState<{configured:boolean;model:string|null}|null>(null);
 async function load(){const values=await Promise.all([images.assets(),images.brandKits(),images.capabilities()]);setAssets(values[0].assets);setKits(values[1].brand_kits);setCapability(values[2]);}
 useEffect(()=>{if(!isRestoring&&!isAuthenticated)router.replace("/auth");},[isAuthenticated,isRestoring,router]);
 useEffect(()=>{if(isAuthenticated)void load().catch(e=>toast.error(e instanceof Error?e.message:"Image Studio unavailable"));},[isAuthenticated]);
 if(isRestoring||!isAuthenticated)return null;
 async function request(){setBusy(true);try{const r=await images.request(prompt,kit||undefined,source||undefined);setPending(r.request_id);toast.success("Approval request created.");}catch(e){toast.error(e instanceof Error?e.message:"Request failed");}finally{setBusy(false);}}
 async function approve(){if(!window.confirm("Approve one image generation? Gemini API charges may apply. No automatic retry will occur."))return;setBusy(true);try{await images.approve(pending);setPending("");await load();toast.success("Generated image saved.");}catch(e){toast.error(e instanceof Error?e.message:"Generation failed");}finally{setBusy(false);}}
 async function upload(file?:File){if(!file)return;try{await images.upload(file);await load();toast.success("Image uploaded to your private asset library.");}catch(e){toast.error(e instanceof Error?e.message:"Upload failed");}}
 return <main style={{minHeight:"100vh",background:"#070708",color:"#eee",padding:28}}><div style={{maxWidth:1000,margin:"0 auto"}}>
 <button onClick={()=>router.push("/dashboard")} style={{background:"none",border:0,color:"#B9A36A"}}>← Dashboard</button>
 <h1 style={{fontSize:32,marginTop:24}}>Image Studio</h1><p style={{color:"#999"}}>PAMASMMA creative intelligence · Generate, refine and govern campaign assets.</p>
 <p style={{color:capability?.configured?"#77D7A6":"#D6B66E",fontSize:12}}>{capability?.configured?"IMAGE MODEL · "+capability.model:"IMAGE MODEL NOT CONFIGURED — no generation will be attempted"}</p>
 <section style={{marginTop:24,padding:20,border:"1px solid #34302A",borderRadius:12,background:"#0D0D0E"}}>
 <h2>Generate or edit an image</h2><p style={{color:"#999",fontSize:13}}>Choose an existing asset to edit it, or leave this blank for text-to-image generation.</p><textarea value={prompt} onChange={e=>setPrompt(e.target.value)} rows={5} placeholder="Describe your campaign visual..." style={{width:"100%",marginTop:12,padding:12,background:"#141414",color:"#eee",border:"1px solid #333",borderRadius:8}}/>
 <div style={{display:"flex",gap:12,marginTop:12,flexWrap:"wrap"}}><select value={source} onChange={e=>setSource(e.target.value)} style={{padding:10,background:"#141414",color:"#eee"}}><option value="">Text-to-image (no source)</option>{assets.map(a=><option key={a.id} value={a.id}>Edit: {a.filename}</option>)}</select><select value={kit} onChange={e=>setKit(e.target.value)} style={{padding:10,background:"#141414",color:"#eee"}}><option value="">No approved brand kit</option>{kits.filter(k=>k.approved).map(k=><option key={k.id} value={k.id}>{k.name}</option>)}</select><button disabled={busy||!capability?.configured||prompt.trim().length<5} onClick={()=>void request()} style={{padding:"10px 16px",background:"#B9A36A",border:0,borderRadius:8}}>Request generation</button></div>
 {pending&&<div style={{marginTop:16,padding:14,border:"1px solid #B9A36A",borderRadius:8}}><p>One request is awaiting approval. Provider usage may be chargeable.</p><button disabled={busy} onClick={()=>void approve()} style={{padding:10,background:"#B9A36A",border:0,borderRadius:8}}>Approve and generate once</button></div>}
 </section>
 <section style={{marginTop:18,padding:20,border:"1px solid #29251D",borderRadius:12}}><h2>Upload an image</h2><p style={{color:"#999",fontSize:13}}>PNG, JPEG or WebP · maximum 8 MiB. Original uploads are stored privately.</p><input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>void upload(e.target.files?.[0])}/></section>
 <section style={{marginTop:24}}><h2>Asset library</h2><div style={{display:"grid",gridTemplateColumns:"repeat(auto-fill,minmax(180px,1fr))",gap:12,marginTop:12}}>{assets.map(a=><div key={a.id} style={{padding:12,border:"1px solid #29251D",borderRadius:10}}><div style={{fontSize:12,color:"#B9A36A"}}>{a.filename}</div><div style={{fontSize:12,color:"#888",marginTop:6}}>{a.prompt||"Uploaded asset"}</div></div>)}</div></section>
 <section style={{marginTop:24,padding:20,border:"1px solid #29251D",borderRadius:12}}><h2>Brand kits</h2><p style={{color:"#999",fontSize:13}}>Brand kit creation, logo attachment and approval management are the next implementation slice. Only previously approved kits can be selected for generation.</p>{kits.map(k=><div key={k.id} style={{padding:8,borderBottom:"1px solid #222"}}>{k.name} · {k.approved?"Approved":"Pending approval"}</div>)}</section>
 </div></main>;
}
