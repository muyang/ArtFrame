'use client';
/**
 * Order a frame: quantity, who and where to deliver to, and one button. Nothing is paid online in the pilot:
 * the order is a request at the listed price and the team calls to confirm payment and delivery.
 * Ordering needs an account so the buyer can follow the order in My frames > Orders.
 */
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowLeft, CircleCheck, LogIn, Minus, Plus, ShoppingBag, UserPlus} from 'lucide-react';
import {api, errorKey, formatMoney, Me, rememberSignedIn} from '@/lib/api';
import StoreShell from './store-shell';
import FrameMockup from './frame-mockup';
import {Order, pick, Product, useAuthStatus, useShowcase} from './store-data';

const MAX_QUANTITY = 10;

export default function BuyPage() {
  const t = useTranslations();
  const locale = useLocale();
  const status = useAuthStatus();
  const works = useShowcase() || [];
  const [product, setProduct] = useState<Product | null | undefined>(undefined);
  const [me, setMe] = useState<Me | null>(null);
  const [quantity, setQuantity] = useState(1);
  const [name, setName] = useState(''), [phone, setPhone] = useState(''), [address, setAddress] = useState(''), [note, setNote] = useState('');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [placed, setPlaced] = useState<Order | null>(null);

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('product');
    if (!id) {window.location.replace(`/${locale}/frames`); return;}
    api<Product>(`/api/store/products/${encodeURIComponent(id)}`).then(setProduct).catch(() => setProduct(null));
  }, [locale]);
  useEffect(() => {
    if (!status?.authenticated) return;
    api<Me>('/api/auth/me').then(m => {setMe(m); setName(old => old || m.user.name);}).catch(() => setMe(null));
  }, [status?.authenticated]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!product) return;
    setBusy(true); setError('');
    try {
      // An account without My frames yet (e.g. an artist) gets a home with the order, where it and later the frame show.
      const home = me && !me.portals.includes('owner') ? t('authDefaultHome', {name: me.user.name}).slice(0, 80) : '';
      setPlaced(await api<Order>('/api/store/orders', {product_id: product.id, quantity, contact_name: name.trim(), phone: phone.trim(), address: address.trim(), note: note.trim(), home_name: home}));
      rememberSignedIn(true);
      window.scrollTo({top: 0});
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }

  const here = product ? `/${locale}/buy?product=${encodeURIComponent(product.id)}` : `/${locale}/frames`;
  const signIn = `/${locale}/signin?next=${encodeURIComponent(here)}`;
  const message = (key: string) => t(t.has(key) ? key : 'requestError');

  if (placed) return <StoreShell current="/frames" contained>
    <section className="order-done">
      <CircleCheck size={40} strokeWidth={1.5}/>
      <h1>{t('buyDoneTitle')}</h1>
      <p>{t('buyDoneBody', {phone: placed.phone})}</p>
      <dl className="order-facts">
        <div><dt>{t('orderNumber')}</dt><dd><strong>{placed.number}</strong></dd></div>
        <div><dt>{t('orderItem')}</dt><dd>{pick(locale, placed.product_name_zh, placed.product_name_en)} × {placed.quantity}</dd></div>
        <div><dt>{t('orderTotal')}</dt><dd>{formatMoney(locale, placed.total_cents)}</dd></div>
      </dl>
      <div className="store-actions-row">
        <a className="store-button primary" href={`/${locale}/owner?view=orders`}>{t('buyViewOrders')}</a>
        <a className="store-button" href={`/${locale}/frames`}>{t('buyBackToFrames')}</a>
      </div>
    </section>
  </StoreShell>;

  return <StoreShell current="/frames" contained>
    <a className="store-back" href={`/${locale}/frames`}><ArrowLeft size={16}/>{t('buyBack')}</a>
    {product === undefined ? <p className="store-empty">{t('loading')}</p>
      : product === null ? <p className="store-empty">{t('product_not_found')} <a href={`/${locale}/frames`}>{t('buyBackToFrames')}</a></p>
      : <div className="buy-layout">
        <section className="buy-summary" aria-label={t('buySummary')}>
          <FrameMockup product={product} works={works} size="small"/>
          <h1>{pick(locale, product.name_zh, product.name_en)}</h1>
          <p className="muted">{pick(locale, product.summary_zh, product.summary_en)}</p>
          {product.stock === 'preorder' && <p className="stock stock-preorder">{t('buyPreorderNote')}</p>}
          <div className="buy-quantity">
            <span>{t('buyQuantity')}</span>
            <div className="stepper">
              <button type="button" aria-label={t('buyLess')} disabled={quantity <= 1} onClick={() => setQuantity(q => Math.max(1, q - 1))}><Minus size={16}/></button>
              <output aria-live="polite">{quantity}</output>
              <button type="button" aria-label={t('buyMore')} disabled={quantity >= MAX_QUANTITY} onClick={() => setQuantity(q => Math.min(MAX_QUANTITY, q + 1))}><Plus size={16}/></button>
            </div>
          </div>
          <dl className="buy-total">
            <div><dt>{t('buyUnitPrice')}</dt><dd>{formatMoney(locale, product.price_cents)}</dd></div>
            <div className="grand"><dt>{t('orderTotal')}</dt><dd>{formatMoney(locale, product.price_cents * quantity)}</dd></div>
          </dl>
          <p className="buy-pay-note">{t('buyPayNote')}</p>
        </section>

        <section className="buy-form-panel">
          {!status ? <p className="muted">{t('loading')}</p>
            : !status.authenticated ? <div className="buy-signin">
              <h2>{t('buySignInTitle')}</h2>
              <p className="muted">{t('buySignInBody')}</p>
              <div className="store-actions-row">
                {status.open_signup && <a className="store-button primary" href={`${signIn}&mode=register`}><UserPlus size={17}/>{t('buyCreateAccount')}</a>}
                <a className={`store-button ${status.open_signup ? '' : 'primary'}`} href={signIn}><LogIn size={17}/>{t('storeSignIn')}</a>
              </div>
              {!status.open_signup && status.support_email && <p className="muted">{t('buySignupClosed', {email: status.support_email})}</p>}
            </div>
            : <form className="buy-form" onSubmit={submit}>
              <h2>{t('buyDeliveryTitle')}</h2>
              {me && <p className="muted">{t('buySignedInAs', {email: me.user.email})}</p>}
              <label className="field-label">{t('buyName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/></label>
              <label className="field-label">{t('buyPhone')}<input required type="tel" minLength={5} maxLength={30} value={phone} onChange={e => setPhone(e.target.value)} autoComplete="tel" placeholder="138 0000 0000"/></label>
              <label className="field-label">{t('buyAddress')}<textarea required rows={3} minLength={5} maxLength={300} value={address} onChange={e => setAddress(e.target.value)} autoComplete="street-address"/></label>
              <label className="field-label">{t('buyNote')}<input maxLength={500} value={note} onChange={e => setNote(e.target.value)} placeholder={t('buyNotePlaceholder')}/></label>
              {error && <p className="form-error" role="alert">{message(error)}</p>}
              <button className="store-button primary wide" disabled={busy}><ShoppingBag size={18}/>{t(busy ? 'sending' : 'buyPlace', {total: formatMoney(locale, product.price_cents * quantity)})}</button>
              <p className="help-text">{t('buyPlaceHint')}</p>
            </form>}
        </section>
      </div>}
  </StoreShell>;
}
