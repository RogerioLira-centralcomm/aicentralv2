import React, {useEffect, useState} from 'react';
import {Dialog, Modal, ModalOverlay} from 'react-aria-components';
import {Button} from '../cadu-design-system/untitled-kit/button.tsx';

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

/** Publish in two choices and one line each: no counts, no change log, no note. Only what blocks is listed. */
export function FlowPublicationDialog({open,name,config,issues,busy,onClose,onPublish,onPublishPlan,hasMeasuredSteps=true}) {
  const [mode,setMode]=useState(hasMeasuredSteps?'measure':'plan');
  useEffect(()=>{if(open)setMode(hasMeasuredSteps?'measure':'plan');},[open,hasMeasuredSteps]);
  if(!open)return null;
  const errors=issues.filter(item=>item.severity==='error');
  const planned=issues.filter(item=>item.code==='planned_step').length;
  const measure=mode==='measure';
  const measureBlocked=errors.length>0||!hasMeasuredSteps;
  return <ModalOverlay className="cadu-ds-overlay cadu-ds-overlay--center" isOpen={open} onOpenChange={value=>{if(!value&&!busy)onClose();}} isDismissable={!busy}>
    <Modal className="cadu-ds-confirm"><Dialog aria-label="Publicar" className="cadu-ds-confirm__dialog flow-publication-dialog">
      <h2>Publicar {name}</h2>
      <fieldset className="flow-publication-mode"><legend className="reports-sr-only">O que publicar</legend>
        <label className={measure?'is-selected':''}><input type="radio" name="publication-mode" value="measure" checked={measure} onChange={()=>setMode('measure')}/><span><strong>Ativar medição</strong><small>{hasMeasuredSteps?'A Super Tag passa a contar os passos prontos.':'Precisa de ao menos um passo com página no ar.'}</small></span></label>
        <label className={mode==='plan'?'is-selected':''}><input type="radio" name="publication-mode" value="plan" checked={mode==='plan'} onChange={()=>setMode('plan')}/><span><strong>Publicar plano</strong><small>Guarda o desenho para aprovação, sem medir.</small></span></label>
      </fieldset>
      {measure&&errors.length>0&&<section className="flow-publication-errors" role="alert"><strong>Corrija antes de medir</strong><ul>{errors.slice(0,3).map((issue,index)=><li key={`${issue.code}:${index}`}>{issue.message}</li>)}</ul>{errors.length>3&&<small>e mais {errors.length-3}.</small>}</section>}
      {measure&&!errors.length&&planned>0&&<p className="flow-publication-planned">{planned===1?'1 passo planejado fica':`${planned} passos planejados ficam`} de fora até ter página no ar.</p>}
      <div className="cadu-ds-confirm__actions"><Button color="secondary" onPress={onClose} isDisabled={busy}>Cancelar</Button>{measure
        ?<Button color="primary" onPress={onPublish} isDisabled={busy||measureBlocked} isLoading={busy}>Ativar medição</Button>
        :<Button color="primary" onPress={onPublishPlan} isDisabled={busy||!config.nodes.length} isLoading={busy}>Publicar plano</Button>}</div>
    </Dialog></Modal>
  </ModalOverlay>;
}
