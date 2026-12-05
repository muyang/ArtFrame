'use client';
import {useEffect, useRef} from 'react';
import {X} from 'lucide-react';
import {useTranslations} from 'next-intl';
export default function Modal({title, onClose, children, wide=false}: {title:string;onClose:()=>void;children:React.ReactNode;wide?:boolean}) {
  const ref=useRef<HTMLDialogElement>(null);
  const t=useTranslations();
  useEffect(()=>{const dialog=ref.current;dialog?.showModal();return()=>dialog?.close();},[]);
  return <dialog ref={ref} className={`workspace-dialog ${wide?'wide':''}`} onCancel={event=>{event.preventDefault();onClose();}} onClick={event=>{if(event.target===ref.current)onClose();}} aria-labelledby="dialog-title"><div className="workspace-dialog-heading"><h2 id="dialog-title">{title}</h2><button className="icon-button" onClick={onClose} aria-label={t('cancel')}><X size={20}/></button></div>{children}</dialog>;
}
