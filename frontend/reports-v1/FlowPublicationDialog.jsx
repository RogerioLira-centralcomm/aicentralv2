import React, {useEffect, useRef, useState} from 'react';
import {ChevronDown} from '@untitledui/icons';

const changed=(before,after)=>{
  const old=new Map((before||[]).map(item=>[item.id,item]));
  const next=new Map((after||[]).map(item=>[item.id,item]));
  return {added:[...next.keys()].filter(id=>!old.has(id)).length,
    removed:[...old.keys()].filter(id=>!next.has(id)).length,
    updated:[...next.keys()].filter(id=>old.has(id)&&JSON.stringify(next.get(id))!==JSON.stringify(old.get(id))).length};
};
export const flowChangeSummary=(before,after)=>({
  nodes:changed(before?.nodes,after?.nodes),edges:changed(before?.edges,after?.edges),
});

/**
 * Publish right from the button: a small menu under it with the two choices, each one click.
 * What blocks measuring and any failure stay inside the menu, so a click never looks like it did nothing.
 */
export function FlowPublishMenu({label,disabled,config,issues,busy,error,onPublish,onPublishPlan,hasMeasuredSteps=true}) {
  const [open,setOpen]=useState(false);
  const box=useRef(null);
  useEffect(()=>{
    if(!open)return undefined;
    const outside=event=>{if(box.current&&!box.current.contains(event.target)&&!busy)setOpen(false);};
    const escape=event=>{if(event.key==='Escape'&&!busy)setOpen(false);};
    document.addEventListener('pointerdown',outside);document.addEventListener('keydown',escape);
    return ()=>{document.removeEventListener('pointerdown',outside);document.removeEventListener('keydown',escape);};
  },[open,busy]);
  const errors=issues.filter(item=>item.severity==='error');
  const planned=issues.filter(item=>item.code==='planned_step').length;
  const measureBlocked=errors.length>0||!hasMeasuredSteps;
  const run=async action=>{if(await action()!==false)setOpen(false);};
  return <span className="flow-publish" ref={box}>
    <button type="button" className="flow-publish__button" disabled={disabled} aria-haspopup="menu" aria-expanded={open} onClick={()=>setOpen(value=>!value)}>
      {busy?'Publicando…':label}<ChevronDown size={16} aria-hidden="true"/></button>
    {open&&<div className="flow-publish__menu" role="menu" aria-label="Publicar">
      <button type="button" role="menuitem" disabled={busy||measureBlocked} onClick={()=>run(onPublish)}>
        <strong>Ativar medição</strong>
        <small>{!hasMeasuredSteps?'Precisa de ao menos um passo com página no ar.':planned?`A Super Tag passa a contar os passos prontos; ${planned===1?'1 planejado fica':`${planned} planejados ficam`} de fora.`:'A Super Tag passa a contar os passos prontos.'}</small></button>
      {errors.length>0&&<ul className="flow-publish__blocked" aria-label="O que impede medir">{errors.slice(0,3).map((issue,index)=><li key={`${issue.code}:${index}`}>{issue.message}</li>)}{errors.length>3&&<li>e mais {errors.length-3}.</li>}</ul>}
      <button type="button" role="menuitem" disabled={busy||!config.nodes.length} onClick={()=>run(onPublishPlan)}>
        <strong>Publicar plano</strong><small>Guarda o desenho para aprovação, sem medir.</small></button>
      {error&&<p className="flow-publish__error" role="alert">{error}</p>}
    </div>}
  </span>;
}
