'use client';
/**
 * Frame detail page.
 *
 * Concept prototypes (all four current models) take a trial registration only: no account, no order,
 * no payment and no delivery promise. A product with `concept` switched off falls through to the pilot
 * order request flow, which still takes no online payment and asks the team to confirm the rest.
 */
import {useEffect, useState} from 'react';
import {useLocale, useTranslations} from 'next-intl';
import {ArrowLeft, CircleCheck, LogIn, Minus, Plus, ShoppingBag, UserPlus} from 'lucide-react';
import {api, errorKey, formatMoney, Me, rememberSignedIn} from '@/lib/api';
import StoreShell from './store-shell';
import {useLink} from './site-context';
import FrameMockup from './frame-mockup';
import {Order, pick, Product, specLines, useAuthStatus, useShowcase} from './store-data';

const MAX_QUANTITY = 10;

export default function BuyPage() {
  const t = useTranslations();
  const locale = useLocale();
  const link = useLink();
  const status = useAuthStatus();
  const works = useShowcase() || [];
  const [product, setProduct] = useState<Product | null | undefined>(undefined);
  const [me, setMe] = useState<Me | null>(null);
  const [quantity, setQuantity] = useState(1);
  const [name, setName] = useState(''), [phone, setPhone] = useState(''), [address, setAddress] = useState(''), [note, setNote] = useState('');
  const [email, setEmail] = useState(''), [city, setCity] = useState('');
  const [preorder, setPreorder] = useState(false), [trialQuantity, setTrialQuantity] = useState('1'), [targetPrice, setTargetPrice] = useState('');
  const [targetCurrency, setTargetCurrency] = useState<'CNY' | 'USD'>(locale === 'zh' ? 'CNY' : 'USD');
  const [installMode, setInstallMode] = useState('wall'), [wallSize, setWallSize] = useState(''), [deliveryWindow, setDeliveryWindow] = useState('');
  const [country, setCountry] = useState(locale === 'zh' ? 'CN' : 'US');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [placed, setPlaced] = useState<Order | null>(null);
  const [trialDone, setTrialDone] = useState<{name: string; email: string; preorder: boolean} | null>(null);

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
    if (!product || product.concept) return;
    setBusy(true); setError('');
    try {
      // An account without My frames yet (e.g. an artist) gets a home with the order, where it and later the frame show.
      const home = me && !me.portals.includes('owner') ? t('authDefaultHome', {name: me.user.name}).slice(0, 80) : '';
      setPlaced(await api<Order>('/api/store/orders', {product_id: product.id, quantity, contact_name: name.trim(), phone: phone.trim(), address: address.trim(), note: note.trim(), home_name: home}));
      rememberSignedIn(true);
      window.scrollTo({top: 0});
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }

  async function submitTrial(event: React.FormEvent) {
    event.preventDefault();
    if (!product) return;
    setBusy(true); setError('');
    try {
      await api('/api/store/trials', {product_id: product.id, name: name.trim(), email: email.trim(), phone: phone.trim(), city: city.trim(), note: note.trim(),
        market: locale === 'zh' ? 'cn' : 'na', country: preorder ? (locale === 'zh' ? 'CN' : country) : '',
        preorder, ...(preorder ? {quantity: Number(trialQuantity), target_price_cents: Math.round(Number(targetPrice) * 100), target_currency: targetCurrency,
          install_mode: installMode, wall_size: wallSize.trim(), delivery_window: deliveryWindow.trim()} : {})});
      setTrialDone({name: name.trim(), email: email.trim(), preorder});
      window.scrollTo({top: 0});
    } catch (e) {setError(errorKey(e));} finally {setBusy(false);}
  }

  const here = product ? `/${locale}/buy?product=${encodeURIComponent(product.id)}` : `/${locale}/frames`;
  const signIn = `/${locale}/signin?next=${encodeURIComponent(here)}`;
  const message = (key: string) => t(t.has(key) ? key : 'requestError');

  if (trialDone) return <StoreShell current="/frames" contained>
    <section className="order-done">
      <CircleCheck size={40} strokeWidth={1.5}/>
      <h1>{t('trialDoneTitle')}</h1>
      <p>{t(trialDone.preorder ? 'trialDonePreorderBody' : 'trialDoneBody', {name: trialDone.name, email: trialDone.email})}</p>
      <p className="help-text">{t('trialNoOrder')}</p>
      <div className="store-actions-row">
        <a className="store-button primary" href={`/${locale}/frames`}>{t('trialDoneBack')}</a>
      </div>
    </section>
  </StoreShell>;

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
      : product.concept ? <div className="buy-layout">
        <section className="buy-summary" aria-label={t('buySummary')}>
          <FrameMockup product={product} works={works} size="small"/>
          <h1>{pick(locale, product.name_zh, product.name_en)}</h1>
          <p><span className="stock stock-concept">{t('stock_concept')}</span></p>
          <p className="muted">{pick(locale, product.summary_zh, product.summary_en)}</p>
          <p className="buy-pay-note">{t('buyPayNote')}</p>
          {specLines(pick(locale, product.specs_zh, product.specs_en)).length > 0 && <>
            <h2 className="trial-specs-title">{t('trialSpecsTitle')}</h2>
            <dl className="product-specs">{specLines(pick(locale, product.specs_zh, product.specs_en)).map(([label, value], k) =>
              <div key={k}>{label && <dt>{label}</dt>}<dd>{value}</dd></div>)}</dl>
            <p className="product-concept-note">{t('productConceptSpecs')}</p>
          </>}
        </section>

        <section className="buy-form-panel">
          <form className="buy-form" onSubmit={submitTrial}>
            <h2>{t('trialHeading')}</h2>
            <p className="muted">{t('trialBody')}</p>
            <label className="field-label">{t('trialName')}<input required maxLength={80} value={name} onChange={e => setName(e.target.value)} autoComplete="name"/></label>
            <label className="field-label">{t('trialEmail')}<input required type="email" maxLength={254} value={email} onChange={e => setEmail(e.target.value)} autoComplete="email"/></label>
            <label className="field-label">{t('trialPhone')}<input type="tel" maxLength={30} value={phone} onChange={e => setPhone(e.target.value)} autoComplete="tel" placeholder="138 0000 0000"/></label>
            <label className="field-label">{t('trialCity')}<input maxLength={80} value={city} onChange={e => setCity(e.target.value)} autoComplete="address-level2"/></label>
            <label className="field-label">{t('trialNote')}<textarea rows={3} maxLength={1000} value={note} onChange={e => setNote(e.target.value)} placeholder={t('trialNotePlaceholder')}/></label>
            <label className="check-row"><input type="checkbox" checked={preorder} onChange={e => setPreorder(e.target.checked)}/><span>{t('trialPreorderCheck')}</span></label>
            {preorder && <div className="trial-preorder">
              <strong>{t('trialPreorderTitle')}</strong>
              <p className="help-text">{t('trialPreorderNote')}</p>
              <div className="trial-preorder-grid">
                <label className="field-label">{t('trialQuantity')}<input required type="number" min={1} max={20} value={trialQuantity} onChange={e => setTrialQuantity(e.target.value)}/></label>
                <label className="field-label">{t('trialTargetPrice')}<input required type="number" min={1} step={1} value={targetPrice} onChange={e => setTargetPrice(e.target.value)}/></label>
                <label className="field-label">{t('trialCurrency')}<select value={targetCurrency} onChange={e => setTargetCurrency(e.target.value as 'CNY' | 'USD')}><option value="CNY">CNY</option><option value="USD">USD</option></select></label>
                <label className="field-label">{t('trialInstallMode')}<select value={installMode} onChange={e => setInstallMode(e.target.value)}><option value="wall">{t('trialInstall_wall')}</option><option value="desk">{t('trialInstall_desk')}</option><option value="stand">{t('trialInstall_stand')}</option><option value="other">{t('trialInstall_other')}</option></select></label>
                {locale !== 'zh' && <label className="field-label">{t('naCountry')}<select value={country} onChange={e => setCountry(e.target.value)}><option value="US">{t('naCountry_US')}</option><option value="CA">{t('naCountry_CA')}</option><option value="MX">{t('naCountry_MX')}</option><option value="other">{t('naCountry_other')}</option></select></label>}
                <label className="field-label trial-preorder-wide">{t('trialWallSize')}<input maxLength={160} value={wallSize} onChange={e => setWallSize(e.target.value)} placeholder={t('trialWallSizePlaceholder')}/></label>
                <label className="field-label trial-preorder-wide">{t('trialDeliveryWindow')}<input maxLength={80} value={deliveryWindow} onChange={e => setDeliveryWindow(e.target.value)} placeholder={t('trialDeliveryWindowPlaceholder')}/></label>
              </div>
            </div>}
            {error && <p className="form-error" role="alert">{message(error)}</p>}
            <button className="store-button primary wide" disabled={busy}>{t(busy ? 'sending' : 'trialSubmit')}</button>
            <p className="help-text">{t('trialPrivacy')} <a href={link('/privacy')}>{t('storePrivacy')}</a></p>
          </form>
        </section>
      </div>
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
