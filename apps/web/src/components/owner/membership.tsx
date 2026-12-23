'use client';
/**
 * Membership of a home: it starts by itself when the first frame is activated, and is renewed with a plan. Renewals are
 * paid offline: the member asks, pays as the note says, and an administrator confirms. What membership is for: showing
 * artists' works and following collections; your own uploads, the sample works and the frames always keep working.
 */
import {useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {BadgeCheck, CalendarClock, Check, Clock3, CreditCard, Frame, Hourglass, Sparkles, X} from 'lucide-react';
import {api, errorKey, formatMoney, MembershipState, MembershipSummary} from '@/lib/api';
import Modal from '../modal';
import {formatDay, Section} from '../shell/gallery';

export type Plan = {id: string; name_zh: string; name_en: string; summary_zh: string; summary_en: string; days: number; price_cents: number};
export type Renewal = {id: string; number: string; plan_id: string; plan_name_zh: string; plan_name_en: string; days: number; price_cents: number;
  status: 'pending' | 'confirmed' | 'cancelled' | 'rejected'; note: string; admin_note: string; payment_reference: string; created_at: number;
  decided_at: number | null; period_start: number | null; period_end: number | null};
export type MemberEvent = {id: string; kind: 'activation' | 'renewal' | 'adjustment'; days: number; until_before: number | null; until_after: number; reference: string; created_at: number};
export type MembershipOrder = {id: string; number: string; description_zh: string; description_en: string; amount_cents: number; currency: string;
  status: 'pending' | 'paid' | 'cancelled' | 'refunded'; provider: string; checkout_url: string; created_at: number; paid_at: number | null};
export type MembershipDetail = MembershipSummary & {home: string; frames: number; included_days: number; grace_days: number; plans: Plan[];
  renewals: Renewal[]; events: MemberEvent[]; orders: MembershipOrder[]; payment_note: {zh: string; en: string}; can_renew: boolean; online_payment: boolean};

const SEAL: Record<MembershipState, typeof BadgeCheck> = {active: BadgeCheck, expiring: Hourglass, grace: Clock3, expired: Clock3, none: Frame};

/** One sentence that says where the membership stands. */
export function useMembershipLine() {
  const t = useTranslations();
  const locale = useLocale();
  return (m: MembershipSummary | null | undefined): string => {
    if (!m || m.state === 'none') return t('mbLine_none');
    if (m.state === 'grace') return t('mbLine_grace', {date: formatDay(locale, m.grace_until)});
    if (m.state === 'expired') return t('mbLine_expired', {date: formatDay(locale, m.member_until)});
    return t(`mbLine_${m.state}`, {days: m.days_left ?? 0, date: formatDay(locale, m.member_until)});
  };
}

/** The card on the member's home: the state at a glance and the one thing to do about it. */
export function MembershipCard({membership, pending, onOpen}: {membership: MembershipSummary | null | undefined; pending: boolean; onOpen: () => void}) {
  const t = useTranslations();
  const line = useMembershipLine();
  const state = membership?.state || 'none';
  const Seal = SEAL[state];
  return <button type="button" className={`mb-card mb-${state}`} onClick={onOpen}>
    <span className="mb-seal"><Seal size={22} strokeWidth={1.5}/></span>
    <span className="mb-card-text"><small>{t('mbTitle')}</small><strong>{t(`mbState_${state}`)}</strong><span>{pending ? t('mbPendingShort') : line(membership)}</span></span>
    <span className="mb-card-go">{t(state === 'active' || state === 'none' || pending ? 'mbOpen' : 'mbRenew')}</span>
  </button>;
}

export function MembershipView({detail, onChanged, onNotice}: {detail: MembershipDetail | null; onChanged: () => Promise<void>; onNotice: (key: string) => void}) {
  const t = useTranslations();
  const locale = useLocale();
  const line = useMembershipLine();
  const [choice, setChoice] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  if (!detail) return <div className="empty"><p>{t('loading')}</p></div>;
  const pick = (zh: string, en: string) => locale === 'zh' ? zh : en;
  const pending = detail.renewals.find(r => r.status === 'pending');
  const Seal = SEAL[detail.state];
  const total = detail.member_since && detail.member_until ? Math.max(1, detail.member_until - detail.member_since) : 1;
  const used = detail.member_since && detail.member_until ? Math.min(1, Math.max(0, (Date.now() / 1000 - detail.member_since) / total)) : 0;
  async function cancel(renewal: Renewal) {
    if (!window.confirm(t('mbCancelConfirm', {number: renewal.number}))) return;
    setBusy(true);
    try {await api(`/api/membership/renewals/${renewal.id}/cancel`, {}); onNotice('mbCancelled'); await onChanged();}
    catch (e) {onNotice(errorKey(e)); await onChanged();} finally {setBusy(false);}
  }
  const eventText = (e: MemberEvent) => e.kind === 'activation' ? t('mbEvent_activation', {frame: e.reference || '—', days: e.days})
    : e.kind === 'renewal' ? t('mbEvent_renewal', {days: e.days, number: e.reference || '—'})
    : t(e.days >= 0 ? 'mbEvent_added' : 'mbEvent_removed', {days: Math.abs(e.days)});
  return <>
    <section className={`mb-hero mb-${detail.state}`}>
      <div className="mb-hero-main">
        <span className="mb-seal large"><Seal size={30} strokeWidth={1.4}/></span>
        <div><p className="g-eyebrow">{detail.home}</p><h2>{t(`mbState_${detail.state}`)}</h2><p className="g-lede">{line(detail)}</p></div>
      </div>
      {detail.member_until && <div className="mb-meter" aria-hidden>
        <div className="mb-meter-track"><span style={{width: `${Math.round(used * 100)}%`}}/></div>
        <div className="mb-meter-ends"><span>{formatDay(locale, detail.member_since)}</span><span>{formatDay(locale, detail.member_until)}</span></div>
      </div>}
      <ul className="mb-gives">
        <li><Sparkles size={17}/><span><strong>{t('mbGive1')}</strong>{t('mbGive1Body')}</span></li>
        <li><CalendarClock size={17}/><span><strong>{t('mbGive2')}</strong>{t('mbGive2Body')}</span></li>
        <li><Frame size={17}/><span><strong>{t('mbGive3')}</strong>{t('mbGive3Body', {days: detail.included_days})}</span></li>
      </ul>
      {!detail.entitled && detail.state !== 'none' && <p className="mb-keeps">{t('mbKeeps')}</p>}
    </section>

    {pending && <section className="mb-pending" role="status">
      <Hourglass size={20} strokeWidth={1.5}/>
      <div><strong>{t('mbPendingTitle', {plan: pick(pending.plan_name_zh, pending.plan_name_en), price: formatMoney(locale, pending.price_cents)})}</strong>
        <p>{t('mbPendingBody', {number: pending.number})}</p>
        {pick(detail.payment_note.zh, detail.payment_note.en) && <p className="mb-pay-note">{pick(detail.payment_note.zh, detail.payment_note.en)}</p>}</div>
      {detail.can_renew && <button className="button small" disabled={busy} onClick={() => void cancel(pending)}>{t('mbCancel')}</button>}
    </section>}

    {detail.plans.length > 0 && <Section eyebrow={t('mbPlansEyebrow')} title={t('mbPlansTitle')} body={t(detail.can_renew ? 'mbPlansBody' : 'mbPlansAskAdmin')}>
      <div className="mb-plans">{detail.plans.map(plan => <article key={plan.id} className="mb-plan">
        <h3>{pick(plan.name_zh, plan.name_en)}</h3>
        <p className="mb-price">{formatMoney(locale, plan.price_cents)}<small>{t('mbPlanDays', {days: plan.days})}</small></p>
        <p className="muted">{pick(plan.summary_zh, plan.summary_en)}</p>
        <button className="button primary" disabled={!detail.can_renew || Boolean(pending)} title={pending ? t('renewal_pending') : undefined}
          onClick={() => setChoice(plan)}>{t('mbChoose')}</button>
      </article>)}</div>
    </Section>}

    {detail.orders.length > 0 && <Section eyebrow={t('mbPaymentsEyebrow')} title={t('mbPaymentsTitle')} body={t('mbPaymentsBody')}>
      <div className="table-wrap"><table className="g-table">
        <thead><tr><th>{t('billingWhen')}</th><th>{t('billingDescription')}</th><th>{t('billingAmount')}</th><th>{t('billingStatus')}</th><th/></tr></thead>
        <tbody>{detail.orders.map(o => <tr key={o.id}>
          <td>{formatDay(locale, o.created_at)}</td><td>{pick(o.description_zh, o.description_en)}</td><td>{formatMoney(locale, o.amount_cents)}</td>
          <td><span className={`tag tag-${o.status === 'paid' ? 'approved' : o.status === 'pending' ? 'pending' : o.status === 'refunded' ? 'bad' : 'muted'}`}>{t(`billingStatus_${o.status}`)}</span></td>
          <td>{o.status === 'pending' && o.checkout_url ? <a className="button small" href={o.checkout_url}>{t('mbContinuePayment')}</a> : null}</td>
        </tr>)}</tbody>
      </table></div>
    </Section>}

    <Section eyebrow={t('mbHistoryEyebrow')} title={t('mbHistoryTitle')} body={t('mbHistoryBody')}>
      {detail.events.length === 0 && detail.renewals.length === 0 ? <div className="empty"><p>{t('mbHistoryNone')}</p></div> : <ol className="mb-timeline">
        {detail.events.map(e => <li key={e.id}><time>{formatDay(locale, e.created_at)}</time>
          <span><strong>{eventText(e)}</strong><small>{t('mbUntil', {date: formatDay(locale, e.until_after)})}</small></span></li>)}
      </ol>}
      {detail.renewals.length > 0 && <><h3 className="g-sub">{t('mbRenewalsTitle')}</h3><div className="table-wrap"><table className="g-table">
        <thead><tr><th>{t('mbColNumber')}</th><th>{t('mbColPlan')}</th><th>{t('mbColPrice')}</th><th>{t('mbColAsked')}</th><th>{t('mbColStatus')}</th></tr></thead>
        <tbody>{detail.renewals.map(r => <tr key={r.id}>
          <td><code>{r.number}</code></td><td>{pick(r.plan_name_zh, r.plan_name_en)}</td><td>{formatMoney(locale, r.price_cents)}</td><td>{formatDay(locale, r.created_at)}</td>
          <td><span className={`tag tag-${r.status === 'confirmed' ? 'approved' : r.status === 'pending' ? 'pending' : r.status === 'rejected' ? 'bad' : 'muted'}`}>{t(`mbRenewal_${r.status}`)}</span>
            {r.status === 'confirmed' && r.period_end ? <small className="cell-note">{t('mbUntil', {date: formatDay(locale, r.period_end)})}</small> : null}
            {r.status === 'rejected' && r.admin_note ? <small className="cell-note">{r.admin_note}</small> : null}</td>
        </tr>)}</tbody>
      </table></div></>}
    </Section>

    {choice && <RenewDialog plan={choice} note={pick(detail.payment_note.zh, detail.payment_note.en)} online={detail.online_payment} onClose={() => setChoice(null)}
      onDone={async () => {setChoice(null); onNotice('mbRequested'); await onChanged();}}/>}
  </>;
}

function RenewDialog({plan, note, online, onClose, onDone}: {plan: Plan; note: string; online: boolean; onClose: () => void; onDone: () => Promise<void>}) {
  const t = useTranslations();
  const locale = useLocale();
  const [message, setMessage] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('');
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {await api('/api/membership/renewals', {plan_id: plan.id, note: message.trim()}); await onDone();}
    catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }
  async function payOnline() {
    setBusy(true); setError('');
    try {
      const result = await api<{url: string}>('/api/membership/checkout', {plan_id: plan.id, locale: locale === 'zh' ? 'zh' : 'en'});
      window.location.assign(result.url);
    } catch (e) {setError(errorKey(e)); setBusy(false);}
  }
  return <Modal title={t('mbRenewTitle')} onClose={onClose}>
    <form className="mb-renew" onSubmit={submit}>
      <div className="mb-renew-plan"><strong>{locale === 'zh' ? plan.name_zh : plan.name_en}</strong><span>{formatMoney(locale, plan.price_cents)} · {t('mbPlanDays', {days: plan.days})}</span></div>
      {online && <p className="mb-pay-hint">{t('mbPayOnlineHint')}</p>}
      <ol className="mb-steps">
        <li><span>1</span>{t('mbStep1')}</li>
        <li><span>2</span><div>{t('mbStep2')}{note && <p className="mb-pay-note">{note}</p>}</div></li>
        <li><span>3</span>{t('mbStep3')}</li>
      </ol>
      <label className="field-label">{t('mbNote')}<textarea rows={2} maxLength={500} value={message} onChange={e => setMessage(e.target.value)} placeholder={t('mbNotePlaceholder')}/></label>
      {error && <p className="form-error" role="alert">{t(t.has(error) ? error : 'requestError')}</p>}
      <div className="modal-actions"><button type="button" className="button" onClick={onClose}><X size={16}/>{t('cancel')}</button>
        <button type="submit" className={`button${online ? '' : ' primary'}`} disabled={busy}><Check size={16}/>{t(busy ? 'sending' : online ? 'mbSendOffline' : 'mbSend')}</button>
        {online && <button type="button" className="button primary" disabled={busy} onClick={() => void payOnline()}><CreditCard size={16}/>{t('mbPayOnline')}</button>}</div>
    </form>
  </Modal>;
}
