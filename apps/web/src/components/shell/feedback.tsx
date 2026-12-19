'use client';
import {useCallback, useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {Mail, Send} from 'lucide-react';
import {api, errorKey, formatTime} from '@/lib/api';
import {useSession} from '../auth-gate';
import Modal from '../modal';
import {StatusBadge} from './ui';

export type FeedbackItem = {id: string; portal: string; category: string; message: string; page: string; status: 'open' | 'resolved';
  reply: string; handled_at: number | null; created_at: number};
export const FEEDBACK_CATEGORIES = ['question', 'problem', 'suggestion', 'content'] as const;

/** "Help & feedback": send a message to the website team and read their replies. */
export default function FeedbackDialog({portal, onClose, initialCategory = 'question', initialMessage = ''}: {portal: 'owner' | 'artist'; onClose: () => void;
  initialCategory?: typeof FEEDBACK_CATEGORIES[number]; initialMessage?: string}) {
  const t = useTranslations();
  const locale = useLocale();
  const {status} = useSession();
  const [category, setCategory] = useState<typeof FEEDBACK_CATEGORIES[number]>(initialCategory);
  const [message, setMessage] = useState(initialMessage);
  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [sent, setSent] = useState(false);
  const load = useCallback(() => api<FeedbackItem[]>('/api/feedback').then(setItems).catch(e => setError(errorKey(e))), []);
  useEffect(() => {void load();}, [load]);
  async function send(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api('/api/feedback', {portal, category, message: message.trim(), page: window.location.pathname + window.location.search});
      setMessage(''); setSent(true); await load();
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  return <Modal title={t('feedbackTitle')} onClose={onClose}>
    <form className="feedback-form" onSubmit={send}>
      <p className="muted">{t('feedbackIntro')}</p>
      <label className="field-label">{t('feedbackCategory')}
        <select value={category} onChange={e => setCategory(e.target.value as typeof category)}>{FEEDBACK_CATEGORIES.map(c => <option key={c} value={c}>{t(`feedbackCategory_${c}`)}</option>)}</select></label>
      <label className="field-label">{t('feedbackMessage')}
        <textarea required rows={4} maxLength={4000} value={message} onChange={e => {setMessage(e.target.value); setSent(false);}} placeholder={t('feedbackPlaceholder')}/></label>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      {sent && <p className="form-success" role="status">{t('feedbackSent')}</p>}
      <div className="modal-actions">
        {status.support_email && <a className="text-link" href={`mailto:${status.support_email}`}><Mail size={15}/>{status.support_email}</a>}
        <button className="button primary" disabled={busy || !message.trim()}><Send size={16}/>{t(busy ? 'sending' : 'feedbackSend')}</button>
      </div>
    </form>
    {items.length > 0 && <section className="feedback-history">
      <h3>{t('feedbackHistory')}</h3>
      {items.map(item => <article key={item.id} className="feedback-entry">
        <div className="feedback-entry-head"><StatusBadge status={item.status} prefix="feedbackStatus_"/><small>{t(`feedbackCategory_${item.category}`)} · {formatTime(locale, item.created_at)}</small></div>
        <p>{item.message}</p>
        {item.reply && <p className="feedback-reply"><strong>{t('feedbackReply')}</strong> {item.reply}</p>}
      </article>)}
    </section>}
  </Modal>;
}
