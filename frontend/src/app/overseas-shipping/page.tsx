'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Card from '@/components/Card';
import Alert from '@/components/Alert';
import Loading from '@/components/Loading';
import PageHeader from '@/components/PageHeader';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { DataSection as FormSection } from '@/components/operational';
import AddressSuggestionDialog from '@/components/AddressSuggestionDialog';
import ChinaAddressGuideDialog from '@/components/ChinaAddressGuideDialog';
import { duplicateSubmitQuestion, useYesNo } from '@/components/YesNoDialog';
import OverseasRecipientPickerModal from '@/components/OverseasRecipientPickerModal';
import {
  createOverseasShipping,
  deleteOverseasSavedAddress,
  deleteOverseasSavedSender,
  downloadOverseasExcelTemplate,
  getOverseasShippingMeta,
  importOverseasExcel,
  listOverseasNations,
  listOverseasSavedAddresses,
  listOverseasSavedHs,
  listOverseasSavedSenders,
  previewOverseasShipping,
  quoteOverseasShipping,
  validateChinaAddress,
  saveOverseasAddress,
  saveOverseasHs,
  saveOverseasSender,
  searchOverseasItemCategories,
  type OverseasDutyQuote,
  type OverseasExcelGroup,
  type OverseasExcelItem,
  type OverseasInvoiceItem,
  type OverseasQuotePart,
  type OverseasSavedAddress,
  type OverseasSavedHs,
  type OverseasSavedSender,
  type OverseasShippingPayload,
} from '@/lib/api';
import { ITEM_CATEGORIES, ITEM_GROUPS, searchItemCategories, type ItemCategory } from '@/lib/item-categories';
import {
  googleMapsApiKey,
  loadGoogleMapsScript,
  parsePlaceResult,
  supportsAddressValidation,
  validateAddressWithGoogle,
} from '@/lib/google-places';

const inputStyle: React.CSSProperties = {
  width: '100%',
  padding: '0.55rem 0.7rem',
  border: '1px solid var(--border)',
  borderRadius: '8px',
  fontFamily: 'inherit',
  fontSize: '0.9rem',
};

const fieldErrorStyle: React.CSSProperties = {
  ...inputStyle,
  borderColor: '#dc2626',
  background: '#fef2f2',
};

type ApiFieldError = { field: string; label: string; chars: string };

function readApiFailure(err: unknown): { message: string; fieldErrors: ApiFieldError[] } {
  const raw = err instanceof Error ? err.message : String(err);
  try {
    const parsed = JSON.parse(raw);
    const detail = parsed?.detail;
    if (detail && typeof detail === 'object') {
      const fieldErrors = Array.isArray(detail.field_errors) ? detail.field_errors : [];
      return { message: String(detail.message || parseApiError(err)), fieldErrors };
    }
  } catch {
    /* ignore */
  }
  return { message: parseApiError(err), fieldErrors: [] };
}

const fieldGrid: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: '1fr 1fr',
  gap: '0.75rem',
};

function HsMenu({
  items,
  activeName,
  onPick,
}: {
  items: ItemCategory[];
  activeName?: string;
  onPick: (cat: ItemCategory) => void;
}) {
  if (!items.length) return null;
  return (
    <div className="overseas-hs-menu">
      {items.map((cat) => (
        <button
          key={cat.id}
          type="button"
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => onPick(cat)}
          style={{ background: activeName && cat.name_en === activeName ? 'var(--color-brand-light)' : undefined }}
        >
          {cat.saved ? '[저장] ' : ''}{cat.name_ko} · {cat.name_en}
          {cat.hs_code ? ` · HS ${cat.hs_code}` : ''}
        </button>
      ))}
    </div>
  );
}

function parseApiError(err: unknown): string {
  if (err instanceof Error) {
    const msg = err.message;
    try {
      const parsed = JSON.parse(msg);
      if (typeof parsed?.detail === 'string') return parsed.detail;
    } catch {
      /* ignore */
    }
    return msg;
  }
  return String(err);
}

function newItem(): OverseasInvoiceItem {
  return { product_name: '', name_en: '', quantity: 1, unit_price_usd: 20, hs_code: '', origin_country: 'KR' };
}

function emptyForm(senderName = '스프링풀필먼트'): OverseasShippingPayload {
  return {
    shipping_method: 'EMS',
    contents_type: 'parcel',
    customs_gubun: 'merchandise',
    countrycd: 'JP',
    sender_name: senderName,
    sender_zipcode: '',
    sender_addr1: '',
    sender_addr2: '',
    sender_addr3: '',
    sender_tel: '',
    receivename: '',
    receivetelno: '',
    receivemail: '',
    receivezipcode: '',
    receiveaddr1: '',
    receiveaddr2: '',
    receiveaddr3: '',
    totweight: 500,
    boxlength: 30,
    boxwidth: 25,
    boxheight: 15,
    items: [newItem()],
    notes: '',
    test_mode: false,
    save_address: false,
    save_address_label: '',
    save_address_default: false,
    save_sender: false,
    save_sender_label: '',
    save_sender_default: false,
  };
}

const METHOD_PREMIUM: Record<OverseasShippingPayload['shipping_method'], string> = {
  EMS: '31',
  EMS_PREMIUM: '32',
  KPACKET: '14',
};

const EXCEL_HS_GROUPS = [
  '화장품·미용',
  '의류',
  ...ITEM_GROUPS.filter((group) => group !== '화장품·미용' && group !== '의류'),
];

const EXCEL_FILLED_GAPS = new Set([
  'HS코드',
  'HS 품목',
  '단가 USD',
  '총중량(g)',
  '가로(cm)',
  '세로(cm)',
  '높이(cm)',
  '원산지',
]);

type ExcelBatch = {
  category: ItemCategory;
  totweight: number;
  boxlength: number;
  boxwidth: number;
  boxheight: number;
  unitPrice: number;
  krwPerUsd: number;
};

function excelUnitUsd(item: OverseasExcelItem, batch: ExcelBatch) {
  const krw = Number(item.payment_krw || 0);
  const qty = item.quantity || 1;
  if (krw > 0 && batch.krwPerUsd > 0) {
    const usd = Math.round((krw / qty / batch.krwPerUsd) * 100) / 100;
    return usd > 0 ? usd : 0.01;
  }
  return item.unit_price_usd || batch.unitPrice;
}

function stampExcelGroup(group: OverseasExcelGroup, batch: ExcelBatch): OverseasExcelGroup {
  return {
    ...group,
    totweight: group.totweight || batch.totweight,
    boxlength: batch.boxlength,
    boxwidth: batch.boxwidth,
    boxheight: batch.boxheight,
    items: group.items.map((item) => ({
      ...item,
      name_en: batch.category.name_en,
      hs_code: batch.category.hs_code,
      origin_country: item.origin_country || 'KR',
      unit_price_usd: excelUnitUsd(item, batch),
    })),
    missing: group.missing.filter((name) => !EXCEL_FILLED_GAPS.has(name)),
  };
}

function excelGroupLabel(group: OverseasExcelGroup) {
  const rows = (group.excel_rows || []).join(', ');
  return [
    rows ? `${rows}행` : '',
    group.bundle_no ? `합포 ${group.bundle_no}` : '합포 없음',
    group.management_no ? `관리 ${group.management_no}` : '',
    group.receivename || '수취인 없음',
  ].filter(Boolean).join(' · ');
}

function excelConfirmLine(group: OverseasExcelGroup, batch: ExcelBatch) {
  const weight = group.totweight || batch.totweight;
  const prices = group.items.map((item) => item.unit_price_usd).filter((price) => price > 0);
  const price = prices.length ? prices.map((value) => `USD ${value}`).join(', ') : `USD ${batch.unitPrice}`;
  return `${excelGroupLabel(group)} · ${weight}g · ${price}`;
}

const GMAPS_KEY = googleMapsApiKey();

export default function OverseasShippingPage() {
  const [token, setToken] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [fieldNotes, setFieldNotes] = useState<Record<string, string>>({});
  const [addressRewrites, setAddressRewrites] = useState<Record<string, { before: string; after: string }>>({});
  const [success, setSuccess] = useState<string | null>(null);
  const [printId, setPrintId] = useState<number | null>(null);
  const [liveReady, setLiveReady] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);
  const { ask, dialog: yesNoDialog } = useYesNo();
  const [defaultSender, setDefaultSender] = useState('스프링풀필먼트');
  const [senderAddr, setSenderAddr] = useState('');
  const [methods, setMethods] = useState<Array<{ code: string; name: string; desc: string }>>([]);
  const [nations, setNations] = useState<Array<{ nationcd: string; nationnm: string; nationfn: string }>>([]);
  const [nationsFallback, setNationsFallback] = useState(false);
  const [nationQuery, setNationQuery] = useState('');
  const [quoteFee, setQuoteFee] = useState<number | null>(null);
  const [quoteLive, setQuoteLive] = useState(false);
  const [quoteVolume, setQuoteVolume] = useState<number | null>(null);
  const [quoteChargeable, setQuoteChargeable] = useState<number | null>(null);
  const [quoteLoading, setQuoteLoading] = useState(false);
  const [quoteError, setQuoteError] = useState<string | null>(null);
  const [quoteDuty, setQuoteDuty] = useState<OverseasDutyQuote | null>(null);
  const [quoteTotal, setQuoteTotal] = useState<number | null>(null);
  const [quoteParcel, setQuoteParcel] = useState<OverseasQuotePart | null>(null);
  const [quoteDocument, setQuoteDocument] = useState<OverseasQuotePart | null>(null);
  const [savedAddresses, setSavedAddresses] = useState<OverseasSavedAddress[]>([]);
  const [selectedSavedId, setSelectedSavedId] = useState('');
  const [recipientPickerOpen, setRecipientPickerOpen] = useState(false);
  const [savedSenders, setSavedSenders] = useState<OverseasSavedSender[]>([]);
  const [selectedSenderId, setSelectedSenderId] = useState('');
  const [savedHs, setSavedHs] = useState<ItemCategory[]>([]);
  const [form, setForm] = useState<OverseasShippingPayload>(emptyForm());
  const [excelGroups, setExcelGroups] = useState<OverseasExcelGroup[]>([]);
  const [excelFailures, setExcelFailures] = useState<string[]>([]);
  const [excelName, setExcelName] = useState('');
  const [excelLoading, setExcelLoading] = useState(false);
  const [excelHsOpen, setExcelHsOpen] = useState(false);
  const [excelHsGroup, setExcelHsGroup] = useState('화장품·미용');
  const [excelHsId, setExcelHsId] = useState('');
  const [excelParcel, setExcelParcel] = useState({
    totweight: '500',
    boxlength: '30',
    boxwidth: '25',
    boxheight: '15',
    unitPrice: '20',
    krwPerUsd: '1400',
  });
  const excelInputRef = useRef<HTMLInputElement | null>(null);
  const excelBatchRef = useRef<ExcelBatch | null>(null);
  const [hsQuery, setHsQuery] = useState<Record<number, string>>({});
  const [hsOpen, setHsOpen] = useState<number | null>(null);
  const [hsMatches, setHsMatches] = useState<Record<number, ItemCategory[]>>({});
  const [pickedRows, setPickedRows] = useState<Record<number, boolean>>({});
  const [bulkItem, setBulkItem] = useState({
    product_name: '',
    name_en: '',
    quantity: '',
    unit_price_usd: '',
    hs_code: '',
    origin_country: '',
  });
  const [bulkHsOpen, setBulkHsOpen] = useState(false);
  const hsTimer = useRef<Record<number, number>>({});
  const [validating, setValidating] = useState(false);
  const [addressHint, setAddressHint] = useState<string | null>(null);
  const [chinaGuideOpen, setChinaGuideOpen] = useState(false);
  const [suggestion, setSuggestion] = useState<{
    title?: string;
    suggestedLabel?: string;
    original: { addr3: string; addr2: string; addr1: string; zip: string };
    suggested: { addr3: string; addr2: string; addr1: string; zip: string; formattedAddress?: string };
  } | null>(null);

  const addr3Ref = useRef<HTMLInputElement>(null);
  const autocompleteRef = useRef<{ setComponentRestrictions: (opts: { country: string }) => void } | null>(null);
  const countryRef = useRef(form.countrycd);
  countryRef.current = form.countrycd;
  const formRef = useRef(form);
  formRef.current = form;
  const tokenRef = useRef(token);
  tokenRef.current = token;
  const nationsRef = useRef(nations);
  nationsRef.current = nations;
  const validateRef = useRef<(opts?: {
    addr3?: string;
    addr2?: string;
    addr1?: string;
    zip?: string;
    countrycd?: string;
    silent?: boolean;
  }) => Promise<void>>(async () => {});

  async function reloadSaved(auth: string) {
    const [addrRes, senderRes, hsRes] = await Promise.all([
      listOverseasSavedAddresses(auth),
      listOverseasSavedSenders(auth),
      listOverseasSavedHs(auth),
    ]);
    setSavedAddresses(addrRes.items || []);
    setSavedSenders(senderRes.items || []);
    setSavedHs(
      (hsRes.items || []).map((h: OverseasSavedHs) => ({
        id: `saved-${h.id}`,
        name_ko: h.name_ko || h.label,
        name_en: h.name_en,
        hs_code: h.hs_code,
        group: h.group_name || '저장품목',
        origin_country: h.origin_country,
        saved: true,
        saved_id: h.id,
        label: h.label,
      })),
    );
    return { addresses: addrRes.items || [], senders: senderRes.items || [] };
  }

  useEffect(() => {
    const stored = localStorage.getItem('token') || '';
    setToken(stored);
    try {
      const raw = localStorage.getItem('user');
      setIsAdmin(raw ? Boolean(JSON.parse(raw).is_admin) : localStorage.getItem('isAdmin') === 'true');
    } catch {
      setIsAdmin(localStorage.getItem('isAdmin') === 'true');
    }
    if (!stored) {
      setError('로그인이 필요합니다.');
      setLoading(false);
      return;
    }
    (async () => {
      try {
        const meta = await getOverseasShippingMeta(stored);
        setLiveReady(meta.live_ready);
        setMethods(meta.methods || []);
        setDefaultSender(meta.sender.name);
        setSenderAddr(meta.sender.addr);
        setForm((prev) => ({
          ...prev,
          sender_name: prev.sender_name || meta.sender.name,
          sender_zipcode: prev.sender_zipcode || meta.sender.zip || '',
          sender_addr1: prev.sender_addr1 || meta.sender.addr1 || '',
          sender_addr2: prev.sender_addr2 || meta.sender.addr2 || '',
          sender_addr3: prev.sender_addr3 || meta.sender.addr3 || '',
          sender_tel: prev.sender_tel || meta.sender.tel || '',
        }));
        const [nationRes, lists] = await Promise.all([
          listOverseasNations(stored, METHOD_PREMIUM.EMS),
          reloadSaved(stored),
        ]);
        const nationItems = nationRes.items || [];
        setNations(nationItems);
        setNationsFallback(!!nationRes.fallback);
        const defSender = lists.senders.find((a) => a.is_default);
        if (defSender) applySender(defSender);
        const def = lists.addresses.find((a) => a.is_default);
        if (def) applySaved(def);
        const keepCountry = def?.countrycd;
        if (keepCountry && !nationItems.some((n) => n.nationcd === keepCountry) && nationItems[0]) {
          setForm((prev) => ({ ...prev, countrycd: nationItems[0].nationcd }));
        }
      } catch (err) {
        setError(parseApiError(err));
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  useEffect(() => {
    if (!GMAPS_KEY || !addr3Ref.current) return;
    let cancelled = false;
    loadGoogleMapsScript(GMAPS_KEY)
      .then(() => {
        if (cancelled || !addr3Ref.current || !window.google?.maps?.places) return;
        if (autocompleteRef.current) {
          autocompleteRef.current.setComponentRestrictions({ country: countryRef.current.toLowerCase() });
          return;
        }
        const ac = new window.google.maps.places.Autocomplete(addr3Ref.current, {
          types: ['address'],
          componentRestrictions: { country: countryRef.current.toLowerCase() },
          fields: ['address_components', 'formatted_address'],
        });
        autocompleteRef.current = ac;
        ac.addListener('place_changed', () => {
          const place = ac.getPlace();
          if (!place.address_components) return;
          const parsed = parsePlaceResult(place, countryRef.current);
          setForm((prev) => ({
            ...prev,
            receiveaddr3: parsed.addr3 || prev.receiveaddr3,
            receiveaddr2: parsed.addr2 || prev.receiveaddr2,
            receiveaddr1: parsed.addr1 || prev.receiveaddr1,
            receivezipcode: parsed.zip || prev.receivezipcode,
          }));
          void validateRef.current({
            addr3: parsed.addr3 || formRef.current.receiveaddr3,
            addr2: parsed.addr2 || formRef.current.receiveaddr2,
            addr1: parsed.addr1 || formRef.current.receiveaddr1,
            zip: parsed.zip || formRef.current.receivezipcode,
            countrycd: countryRef.current,
          });
        });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [form.countrycd, loading]);

  useEffect(() => {
    if (form.countrycd === 'CN') setChinaGuideOpen(true);
  }, [form.countrycd]);

  useEffect(() => {
    if (!token || loading || !form.countrycd || form.totweight < 1) {
      if (form.totweight < 1) {
        setQuoteFee(null);
        setQuoteError(null);
        setQuoteDuty(null);
        setQuoteTotal(null);
        setQuoteParcel(null);
        setQuoteDocument(null);
        setQuoteVolume(null);
        setQuoteChargeable(null);
      }
      return;
    }
    const customsValue = form.items.reduce(
      (sum, item) => sum + Number(item.unit_price_usd || 0) * Number(item.quantity || 0),
      0,
    );
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setQuoteLoading(true);
      try {
        const res = await quoteOverseasShipping(token, {
          shipping_method: form.shipping_method,
          contents_type: form.contents_type || 'parcel',
          customs_gubun: form.customs_gubun || 'merchandise',
          countrycd: form.countrycd,
          totweight: form.totweight,
          boxlength: form.boxlength,
          boxwidth: form.boxwidth,
          boxheight: form.boxheight,
          customs_value_usd: customsValue,
          sender_name: form.sender_name,
          duty_items: form.items.map((item) => ({
            hs_code: item.hs_code || '',
            unit_price_usd: Number(item.unit_price_usd || 0),
            quantity: Number(item.quantity || 0),
          })),
        });
        if (cancelled) return;
        setQuoteLive(!!res.live);
        setQuoteDuty(res.duty || null);
        setQuoteTotal(res.payableTotal ?? null);
        setQuoteParcel(res.parcel || null);
        setQuoteDocument(res.document ?? null);
        setQuoteVolume(res.volume_weight ?? null);
        setQuoteChargeable(res.chargeable_weight ?? null);
        if (res.ok && res.totalFee != null) {
          setQuoteFee(res.totalFee);
          setQuoteError(null);
        } else {
          setQuoteFee(null);
          setQuoteError(res.error || '해당 국가 또는 서비스 요금을 조회할 수 없습니다.');
        }
      } catch (err) {
        if (!cancelled) {
          setQuoteFee(null);
          setQuoteDuty(null);
          setQuoteTotal(null);
          setQuoteParcel(null);
          setQuoteDocument(null);
          setQuoteVolume(null);
          setQuoteChargeable(null);
          setQuoteError(parseApiError(err));
        }
      } finally {
        if (!cancelled) setQuoteLoading(false);
      }
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [token, loading, form.shipping_method, form.contents_type, form.customs_gubun, form.sender_name, form.countrycd, form.totweight, form.boxlength, form.boxwidth, form.boxheight, form.items]);

  const triggerAddressValidation = useCallback(async (override?: {
    addr3?: string;
    addr2?: string;
    addr1?: string;
    zip?: string;
    countrycd?: string;
    silent?: boolean;
  }) => {
    const current = formRef.current;
    const addr3 = (override?.addr3 ?? current.receiveaddr3).trim();
    const addr2 = override?.addr2 ?? current.receiveaddr2;
    const addr1 = override?.addr1 ?? current.receiveaddr1;
    const zip = override?.zip ?? current.receivezipcode;
    const countrycd = override?.countrycd ?? current.countrycd;
    const silent = !!override?.silent;

    if (!addr3) {
      if (!silent) window.alert('수취인 상세주소를 입력한 뒤 검증하세요.');
      return;
    }
    if (countrycd.toUpperCase() === 'CN') {
      const auth = tokenRef.current;
      if (!auth) {
        if (!silent) window.alert('로그인 후 중국 주소를 검증할 수 있습니다.');
        return;
      }
      setValidating(true);
      setAddressHint(null);
      try {
        const result = await validateChinaAddress(auth, {
          receiveaddr1: addr1,
          receiveaddr2: addr2,
          receiveaddr3: addr3,
          receivezipcode: zip,
        });
        if (result.ok) {
          setAddressHint(result.message);
          if (!silent) window.alert(result.message);
          return;
        }
        const nextAddr1 = result.suggested_addr1 || addr1;
        const nextAddr2 = result.suggested_addr2 || addr2;
        const nextAddr3 = result.suggested_addr3 || addr3;
        const nextZip = result.zipcode || zip;
        const changed = nextAddr1 !== addr1 || nextAddr2 !== addr2 || nextAddr3 !== addr3 || nextZip !== zip;
        if (changed && (result.suggested_addr1 || result.suggested_addr2 || result.suggested_addr3)) {
          setAddressHint(result.message);
          setSuggestion({
            title: nextAddr3 !== addr3 ? '지도에서 찾은 주소로 바꿀까요?' : '우편번호에 맞는 성으로 바꿀까요?',
            suggestedLabel: nextAddr3 !== addr3 ? '지도 기준' : '우편번호 기준',
            original: { addr3, addr2, addr1, zip },
            suggested: {
              addr3: nextAddr3,
              addr2: nextAddr2,
              addr1: nextAddr1,
              zip: nextZip,
              formattedAddress: [nextAddr3, nextAddr2, nextAddr1, nextZip].filter(Boolean).join(', '),
            },
          });
          return;
        }
        setAddressHint(result.message);
        if (!silent) window.alert(result.message);
      } catch (err) {
        const message = parseApiError(err);
        setAddressHint(message);
        if (!silent) window.alert(message);
      } finally {
        setValidating(false);
      }
      return;
    }
    if (!GMAPS_KEY) {
      if (!silent) window.alert('구글 주소키가 없어 검증할 수 없습니다.');
      return;
    }
    if (!supportsAddressValidation(countrycd)) {
      setAddressHint(`${countrycd}는 구글 주소검증이 없습니다. 접수할 때 영문으로 바꿉니다.`);
      return;
    }

    setValidating(true);
    setAddressHint(null);
    try {
      const result = await validateAddressWithGoogle(GMAPS_KEY, {
        addr3,
        addr2,
        addr1,
        zip,
        countryCode: countrycd,
      });
      if (!result) {
        if (!silent) window.alert('구글 주소검증에 실패했습니다. 주소를 다시 확인해주세요.');
        return;
      }
      if (result.isSame) {
        setAddressHint('구글 주소와 일치합니다.');
        if (!silent) window.alert('구글 주소검증 완료. 입력 주소가 추천 주소와 같습니다.');
        return;
      }
      setSuggestion({
        original: { addr3, addr2, addr1, zip },
        suggested: {
          addr3: result.suggestedAddr3,
          addr2: result.suggestedAddr2,
          addr1: result.suggestedAddr1,
          zip: result.suggestedZip,
          formattedAddress: result.formattedAddress,
        },
      });
    } finally {
      setValidating(false);
    }
  }, []);

  validateRef.current = triggerAddressValidation;

  function applySaved(item: OverseasSavedAddress) {
    setSelectedSavedId(String(item.id));
    const allowed = nationsRef.current.some((n) => n.nationcd === item.countrycd) || nationsRef.current.length === 0;
    if (!allowed) {
      window.alert(`${item.label} 의 국가 ${item.countrycd} 는 현재 배송방법으로 발송할 수 없습니다. 배송방법 또는 국가를 바꿔주세요.`);
    }
    setForm((prev) => ({
      ...prev,
      countrycd: allowed ? item.countrycd : prev.countrycd,
      receivename: item.recipient_name,
      receivetelno: item.recipient_phone,
      receivemail: item.recipient_email,
      receivezipcode: item.zipcode,
      receiveaddr1: item.addr1,
      receiveaddr2: item.addr2,
      receiveaddr3: item.addr3,
    }));
  }

  function applySender(item: OverseasSavedSender) {
    setSelectedSenderId(String(item.id));
    setForm((prev) => ({
      ...prev,
      sender_name: item.name,
      sender_tel: item.phone,
      sender_zipcode: item.zipcode,
      sender_addr1: item.addr1,
      sender_addr2: item.addr2,
      sender_addr3: item.addr3,
    }));
  }

  async function changeMethod(code: OverseasShippingPayload['shipping_method']) {
    setForm((prev) => ({
      ...prev,
      shipping_method: code,
      contents_type: code === 'KPACKET' ? 'parcel' : (prev.contents_type || 'parcel'),
    }));
    if (!token) return;
    try {
      const nationRes = await listOverseasNations(token, METHOD_PREMIUM[code]);
      const items = nationRes.items || [];
      setNations(items);
      setNationsFallback(!!nationRes.fallback);
      setNationQuery('');
      const current = formRef.current.countrycd;
      const ok = items.some((n) => n.nationcd === current);
      const nextCountry = ok ? current : (items[0]?.nationcd || '');
      if (!ok && current && nextCountry && current !== nextCountry) {
        window.alert(`${current} 는 이 배송방법 발송 가능 국가가 아닙니다. ${nextCountry} 로 바꿉니다.`);
      }
      setForm((prev) => ({
        ...prev,
        shipping_method: code,
        contents_type: code === 'KPACKET' ? 'parcel' : (prev.contents_type || 'parcel'),
        countrycd: nextCountry,
      }));
    } catch (err) {
      setError(parseApiError(err));
    }
  }

  function clearMark(field: string) {
    setFieldErrors((prev) => {
      if (!prev[field]) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });
    setFieldNotes((prev) => {
      if (!prev[field]) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });
    setAddressRewrites((prev) => {
      if (!prev[field]) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });
  }

  function styleFor(field: string): React.CSSProperties {
    return fieldErrors[field] ? fieldErrorStyle : inputStyle;
  }

  function FieldMark({ field }: { field: string }) {
    if (fieldErrors[field]) {
      const text = field === 'receivemail'
        ? '영문 이메일로 입력해주세요.'
        : `우체국에 넣을 수 없는 문자: ${fieldErrors[field]}`;
      return <span className="tw-text-[#b91c1c] tw-text-[0.78rem] tw-font-semibold">{text}</span>;
    }
    if (fieldNotes[field]) {
      return <span className="tw-text-[#1d4ed8] tw-text-[0.78rem]">{fieldNotes[field]}</span>;
    }
    return null;
  }

  function updateItem(index: number, patch: Partial<OverseasInvoiceItem>) {
    setForm((prev) => ({
      ...prev,
      items: prev.items.map((item, i) => (i === index ? { ...item, ...patch } : item)),
    }));
  }

  function applyToPicked(patch: Partial<OverseasInvoiceItem> | ((item: OverseasInvoiceItem) => Partial<OverseasInvoiceItem>)) {
    if (!form.items.some((_, i) => pickedRows[i])) {
      window.alert('값을 넣을 행을 선택하세요.');
      return;
    }
    setForm((prev) => ({
      ...prev,
      items: prev.items.map((item, i) => {
        if (!pickedRows[i]) return item;
        const next = typeof patch === 'function' ? patch(item) : patch;
        return { ...item, ...next };
      }),
    }));
  }

  function applyBulkProduct() {
    const value = bulkItem.product_name.trim();
    if (!value) {
      window.alert('제품명을 입력하세요.');
      return;
    }
    applyToPicked({ product_name: value });
  }

  function applyBulkName() {
    const value = bulkItem.name_en.trim();
    if (!value) {
      window.alert('품목을 입력하세요.');
      return;
    }
    const hit = [...savedHs, ...ITEM_CATEGORIES].find(
      (cat) => cat.name_ko === value || cat.name_en.toLowerCase() === value.toLowerCase(),
    );
    applyToPicked({
      name_en: hit?.name_en || value,
      ...(hit?.hs_code ? { hs_code: hit.hs_code } : {}),
      ...(hit?.origin_country ? { origin_country: hit.origin_country } : {}),
    });
    setBulkHsOpen(false);
  }

  function applyBulkQuantity() {
    const quantity = parseInt(bulkItem.quantity, 10);
    if (!quantity || quantity < 1) {
      window.alert('수량을 입력하세요.');
      return;
    }
    applyToPicked({ quantity });
  }

  function applyBulkPrice() {
    const unit_price_usd = parseFloat(bulkItem.unit_price_usd);
    if (!unit_price_usd || unit_price_usd <= 0) {
      window.alert('단가 USD를 입력하세요.');
      return;
    }
    applyToPicked({ unit_price_usd });
  }

  function applyBulkHs() {
    const hs = bulkItem.hs_code.replace(/\D/g, '');
    if (!hs) {
      window.alert('HS코드를 입력하세요.');
      return;
    }
    applyToPicked({ hs_code: hs });
  }

  function applyBulkOrigin() {
    const origin = bulkItem.origin_country.trim().toUpperCase();
    if (!origin) {
      window.alert('원산지를 입력하세요.');
      return;
    }
    applyToPicked({ origin_country: origin });
  }

  function deletePickedRows() {
    if (!form.items.some((_, i) => pickedRows[i])) {
      window.alert('삭제할 행을 선택하세요.');
      return;
    }
    setForm((prev) => {
      const next = prev.items.filter((_, i) => !pickedRows[i]);
      return { ...prev, items: next.length ? next : [newItem()] };
    });
    setPickedRows({});
    setHsOpen(null);
  }

  function deleteItemRow(index: number) {
    setPickedRows((prev) => {
      const next: Record<number, boolean> = {};
      Object.entries(prev).forEach(([key, on]) => {
        const i = Number(key);
        if (!on || i === index) return;
        next[i > index ? i - 1 : i] = true;
      });
      return next;
    });
    setForm((prev) => ({ ...prev, items: prev.items.filter((_, idx) => idx !== index) }));
  }

  function pickCategory(index: number, cat: ItemCategory) {
    updateItem(index, {
      name_en: cat.id === 'other' ? '' : cat.name_en,
      hs_code: cat.hs_code,
      origin_country: cat.origin_country || 'KR',
    });
    setHsQuery((prev) => ({ ...prev, [index]: '' }));
    setHsOpen(null);
  }

  function searchHs(index: number, query: string) {
    setHsQuery((prev) => ({ ...prev, [index]: query }));
    setHsOpen(index);
    const local = searchItemCategories(query, savedHs).slice(0, 12);
    setHsMatches((prev) => ({ ...prev, [index]: local }));
    if (!token) return;
    window.clearTimeout(hsTimer.current[index]);
    hsTimer.current[index] = window.setTimeout(async () => {
      try {
        const res = await searchOverseasItemCategories(token, query);
        const remote: ItemCategory[] = (res.items || []).map((item) => ({
          id: item.id,
          name_ko: item.name_ko,
          name_en: item.name_en,
          hs_code: item.hs_code,
          group: item.group,
        }));
        const seen = new Set<string>();
        const merged: ItemCategory[] = [];
        for (const cat of [...local.filter((c) => c.saved), ...remote, ...local]) {
          const key = `${cat.hs_code}|${cat.name_en}|${cat.id}`;
          if (seen.has(key)) continue;
          seen.add(key);
          merged.push(cat);
        }
        setHsMatches((prev) => ({ ...prev, [index]: merged.slice(0, 20) }));
      } catch {
        /* keep local */
      }
    }, 220);
  }

  async function handleSaveAddressNow() {
    if (!token) return;
    setError(null);
    setSuccess(null);
    try {
      await saveOverseasAddress(token, {
        label: (form.save_address_label || form.receivename || '').trim() || '해외주소',
        recipient_name: form.receivename,
        recipient_phone: form.receivetelno,
        recipient_email: form.receivemail,
        countrycd: form.countrycd,
        zipcode: form.receivezipcode,
        addr1: form.receiveaddr1,
        addr2: form.receiveaddr2,
        addr3: form.receiveaddr3,
        is_default: !!form.save_address_default,
      });
      setSuccess('수취인을 저장했습니다.');
      await reloadSaved(token);
    } catch (err) {
      setError(parseApiError(err));
    }
  }

  async function handleSaveSenderNow() {
    if (!token) return;
    setError(null);
    setSuccess(null);
    try {
      await saveOverseasSender(token, {
        label: (form.save_sender_label || form.sender_name || '').trim() || defaultSender,
        name: (form.sender_name || '').trim() || defaultSender,
        phone: form.sender_tel || '',
        zipcode: form.sender_zipcode || '',
        addr1: form.sender_addr1 || '',
        addr2: form.sender_addr2 || '',
        addr3: form.sender_addr3 || '',
        is_default: !!form.save_sender_default,
      });
      setSuccess('발송인을 저장했습니다.');
      await reloadSaved(token);
    } catch (err) {
      setError(parseApiError(err));
    }
  }

  async function handleSaveHs(index: number) {
    if (!token) return;
    const item = form.items[index];
    setError(null);
    setSuccess(null);
    try {
      await saveOverseasHs(token, {
        label: item.name_en,
        name_ko: item.name_en,
        name_en: item.name_en,
        hs_code: item.hs_code || '',
        origin_country: item.origin_country || 'KR',
        group_name: '저장품목',
      });
      setSuccess(`HS ${item.hs_code} 를 저장했습니다. 다음 접수부터 검색됩니다.`);
      await reloadSaved(token);
    } catch (err) {
      setError(parseApiError(err));
    }
  }

  async function handleDeleteSaved() {
    if (!token || !selectedSavedId) return;
    if (!window.confirm('선택한 저장 주소를 삭제할까요?')) return;
    try {
      await deleteOverseasSavedAddress(token, Number(selectedSavedId));
      setSelectedSavedId('');
      await reloadSaved(token);
    } catch (err) {
      setError(parseApiError(err));
    }
  }

  async function handleDeleteSavedSender() {
    if (!token || !selectedSenderId) return;
    if (!window.confirm('선택한 발송인을 삭제할까요?')) return;
    try {
      await deleteOverseasSavedSender(token, Number(selectedSenderId));
      setSelectedSenderId('');
      await reloadSaved(token);
    } catch (err) {
      setError(parseApiError(err));
    }
  }

  function applyExcelGroup(group: OverseasExcelGroup, quiet = false) {
    const allowed = !group.countrycd || nations.some((n) => n.nationcd === group.countrycd) || nations.length === 0;
    if (group.countrycd && !allowed) {
      window.alert(`엑셀의 국가 ${group.countrycd} 는 현재 배송방법으로 발송할 수 없습니다. 배송방법을 바꾸거나 국가를 직접 선택하세요.`);
    }
    const items = (group.items.length ? group.items : [newItem()]).map((item) => {
      const orderName = (item.product_name || '').trim();
      const hit = orderName
        ? [...savedHs, ...ITEM_CATEGORIES].find(
          (cat) => cat.name_ko === orderName || cat.name_en.toLowerCase() === orderName.toLowerCase(),
        )
        : undefined;
      return {
        product_name: orderName,
        name_en: item.name_en || hit?.name_en || '',
        quantity: item.quantity || 1,
        unit_price_usd: item.unit_price_usd || 0,
        hs_code: item.hs_code || hit?.hs_code || '',
        origin_country: item.origin_country || (hit?.origin_country ?? ''),
      };
    });
    setSelectedSavedId('');
    setNationQuery('');
    setPickedRows({});
    setForm((prev) => ({
      ...prev,
      countrycd: allowed && group.countrycd ? group.countrycd : prev.countrycd,
      receivename: group.receivename,
      receivetelno: group.receivetelno,
      receivemail: group.receivemail || '',
      receivezipcode: group.receivezipcode,
      receiveaddr1: group.receiveaddr1,
      receiveaddr2: group.receiveaddr2,
      receiveaddr3: group.receiveaddr3,
      totweight: group.totweight || prev.totweight,
      boxlength: group.boxlength || prev.boxlength,
      boxwidth: group.boxwidth || prev.boxwidth,
      boxheight: group.boxheight || prev.boxheight,
      notes: group.notes || '',
      items,
    }));
    const nation = nations.find((n) => n.nationcd === group.countrycd);
    const filled = [
      group.receivename ? `수취인 ${group.receivename}` : '',
      group.receivetelno ? '연락처' : '',
      group.countrycd ? `국가 ${nation?.nationnm || group.countrycd}` : '',
      group.receivezipcode ? `우편번호 ${group.receivezipcode}` : '',
      group.receiveaddr3 ? '주소' : '',
      items.length ? `수량 ${items.length}줄` : '',
    ].filter(Boolean);
    const blank = group.missing.length ? ` 비어 있는 항목: ${group.missing.join(', ')}.` : '';
    const addressNote = group.address_english === 'google'
      ? ' 주소는 구글이 확인한 영문 주소로 바꿨습니다.'
      : group.address_english === 'romanized'
        ? ' 주소는 영문으로 바꿨습니다.'
        : '';
    if (quiet) return;
    setError(null);
    setSuccess(`엑셀 1건을 입력란에 채웠습니다. ${filled.join(' · ')}.${blank}${addressNote} 빈 칸을 채운 뒤 접수하세요.`);
  }

  function openExcelUpload() {
    if (!token) {
      setError('로그인 후 엑셀을 올릴 수 있습니다.');
      return;
    }
    setExcelParcel({
      totweight: String(form.totweight || 500),
      boxlength: String(form.boxlength || 30),
      boxwidth: String(form.boxwidth || 25),
      boxheight: String(form.boxheight || 15),
      unitPrice: String(form.items.find((item) => item.unit_price_usd > 0)?.unit_price_usd || 20),
      krwPerUsd: excelParcel.krwPerUsd || '1400',
    });
    setExcelHsOpen(true);
  }

  function proceedExcelFile() {
    const category = ITEM_CATEGORIES.find((item) => item.id === excelHsId);
    const totweight = Math.round(Number(excelParcel.totweight));
    const boxlength = Math.round(Number(excelParcel.boxlength));
    const boxwidth = Math.round(Number(excelParcel.boxwidth));
    const boxheight = Math.round(Number(excelParcel.boxheight));
    const unitPrice = Number(excelParcel.unitPrice);
    const krwPerUsd = Number(excelParcel.krwPerUsd);
    if (!category?.hs_code) {
      setError('HS코드를 선택하세요.');
      return;
    }
    if (!totweight || totweight < 1 || !boxlength || !boxwidth || !boxheight || !unitPrice || unitPrice <= 0 || !krwPerUsd || krwPerUsd <= 0) {
      setError('무게, 박스 크기, 단가, 환율을 입력하세요.');
      return;
    }
    excelBatchRef.current = { category, totweight, boxlength, boxwidth, boxheight, unitPrice, krwPerUsd };
    setError(null);
    setExcelHsOpen(false);
    excelInputRef.current?.click();
  }

  function payloadFromExcel(group: OverseasExcelGroup, batch: ExcelBatch): OverseasShippingPayload {
    return {
      ...form,
      test_mode: Boolean(isAdmin && form.test_mode),
      countrycd: group.countrycd,
      receivename: group.receivename,
      receivetelno: group.receivetelno,
      receivemail: group.receivemail || '',
      receivezipcode: group.receivezipcode,
      receiveaddr1: group.receiveaddr1,
      receiveaddr2: group.receiveaddr2,
      receiveaddr3: group.receiveaddr3,
      notes: group.notes || '',
      totweight: group.totweight || batch.totweight,
      boxlength: batch.boxlength,
      boxwidth: batch.boxwidth,
      boxheight: batch.boxheight,
      bundle_no: group.bundle_no || '',
      management_no: group.management_no || '',
      save_address: false,
      save_sender: false,
      items: group.items.map((item) => ({
        product_name: item.product_name,
        name_en: batch.category.name_en,
        quantity: item.quantity || 1,
        unit_price_usd: excelUnitUsd(item, batch),
        hs_code: batch.category.hs_code,
        origin_country: item.origin_country || 'KR',
      })),
    };
  }

  async function submitExcelGroups(groups: OverseasExcelGroup[], batch: ExcelBatch) {
    const ready = groups.filter((group) => group.countrycd);
    const skipped = groups.filter((group) => !group.countrycd);
    if (!ready.length) {
      setExcelFailures(skipped.map((group) => `${excelGroupLabel(group)}: 국가를 읽지 못했습니다.`));
      setError(null);
      if (groups[0]) applyExcelGroup(groups[0], true);
      return;
    }
    const names = ready.slice(0, 8).map((group) => excelConfirmLine(group, batch)).join('\n');
    const more = ready.length > 8 ? `\n외 ${ready.length - 8}건` : '';
    const skippedLine = skipped.length
      ? `\n접수하지 않는 행:\n${skipped.map((group) => excelGroupLabel(group)).join('\n')}`
      : '';
    const mode = liveReady && !(isAdmin && form.test_mode) ? '실접수' : '테스트 접수';
    const ok = window.confirm(
      `${ready.length}건을 우체국에 ${mode} 합니다.${skippedLine}\n\n` +
        `HS: ${batch.category.name_ko} (${batch.category.hs_code})\n` +
        `박스 ${batch.boxlength}×${batch.boxwidth}×${batch.boxheight}cm · 환율 1달러 ${batch.krwPerUsd}원\n` +
        `엑셀 중량과 원화 결제금액이 있으면 그 값을 쓰고, 없으면 창의 무게와 단가를 씁니다.\n\n${names}${more}`,
    );
    if (!ok) {
      if (groups[0]) applyExcelGroup(groups[0], true);
      setSuccess('접수를 보류했습니다. 합포를 누르면 그 건만 입력란에 넣습니다.');
      return;
    }
    setSaving(true);
    const failures: string[] = skipped.map((group) => `${excelGroupLabel(group)}: 국가를 읽지 못했습니다.`);
    const accepted: string[] = [];
    let done = 0;
    let lastId: number | null = null;
    for (const group of ready) {
      const label = excelGroupLabel(group);
      if (!group.items.length) {
        failures.push(`${label}: 품목이 없습니다.`);
        continue;
      }
      try {
        const result = await createOverseasShipping(token, payloadFromExcel(group, batch));
        if (result.duplicate_guard) {
          failures.push(`${label}: 같은 내용이 있어 건너뜀${result.tracking_no ? ` (${result.tracking_no})` : ''}`);
        } else {
          done += 1;
          lastId = result.id;
          accepted.push(`${label}: ${result.tracking_no || result.order_no}`);
        }
      } catch (err) {
        failures.push(`${label}: ${parseApiError(err)}`);
      }
    }
    setSaving(false);
    setPrintId(done === 1 ? lastId : null);
    setExcelFailures(failures);
    if (groups[0]) applyExcelGroup(groups[0], true);
    if (done > 0) setSuccess(`${done}/${ready.length}건 접수했습니다. ${accepted.join(' · ')}`);
    if (!done && !failures.length) setError('접수할 합포가 없습니다.');
  }

  async function handleExcelFile(file: File | null) {
    if (!file || !token) return;
    const batch = excelBatchRef.current;
    setExcelLoading(true);
    setError(null);
    setSuccess(null);
    setExcelFailures([]);
    try {
      const res = await importOverseasExcel(token, file);
      const groups = res.groups || [];
      if (!groups.length) {
        setError('엑셀에서 접수할 주문을 찾지 못했습니다.');
        setExcelGroups([]);
        return;
      }
      const stamped = batch ? groups.map((group) => stampExcelGroup(group, batch)) : groups;
      setExcelName(file.name);
      setExcelGroups(stamped);
      if (batch) {
        await submitExcelGroups(stamped, batch);
      } else if (stamped.length === 1) {
        applyExcelGroup(stamped[0]);
      } else {
        setSuccess(`합포 ${stamped.length}건이 있습니다. 접수할 1건을 선택하세요.`);
      }
    } catch (err) {
      setExcelGroups([]);
      setError(parseApiError(err));
    } finally {
      setExcelLoading(false);
      if (excelInputRef.current) excelInputRef.current.value = '';
    }
  }

  async function handleSubmit() {
    setSaving(true);
    setError(null);
    setFieldErrors({});
    setSuccess(null);
    setPrintId(null);
    try {
      const payload = { ...form, test_mode: Boolean(isAdmin && form.test_mode) };
      const previewRes = await previewOverseasShipping(token, payload);
      const p = previewRes.preview;
      const notes: Record<string, string> = {};
      for (const row of p.text_corrections || []) {
        if (row.field) notes[row.field] = `${row.before} → ${row.after}`;
      }
      for (const [field, row] of Object.entries(addressRewrites)) {
        const current = String((form as unknown as Record<string, unknown>)[field] ?? '');
        if (!notes[field] && current === row.after) notes[field] = `${row.before} → ${row.after}`;
      }
      setFieldNotes(notes);
      const feeText = p.expected_fee != null ? `${p.expected_fee.toLocaleString()}원` : '조회 실패(접수는 가능)';
      const duty = p.duty;
      const formulaText = duty?.formula?.length
        ? `\n${duty.formula.map((row) => `${row.label}: ${row.value}${row.expr ? ` (${row.expr})` : ''}`).join('\n')}`
        : '';
      const dutyLine = duty?.dutyPrepaid && duty.depositKrw
        ? `\n관세 선납(DDP): ${duty.depositKrw.toLocaleString()}원` +
          (duty.estimateUsd ? ` (USD ${duty.estimateUsd.toFixed(2)})` : '') +
          (duty.ddpPath === 'premium' ? ' · FedEx DDP' : '') +
          formulaText
        : duty?.showsLocalEstimate
          ? `\n현지 세금 예비(합계 제외): ${(duty.localEstimateKrw || 0).toLocaleString()}원` +
            (duty.collectionNote ? `\n${duty.collectionNote}` : '')
          : duty?.ineligibleReason
            ? `\n관세 선납: ${duty.ineligibleReason}`
            : duty?.collectionNote
              ? `\n${duty.collectionNote}`
              : '';
      const totalLine = p.expected_fee != null && duty?.dutyPrepaid
        ? `\n합계: ${(p.expected_fee + duty.depositKrw).toLocaleString()}원`
        : '';
      const mode = liveReady && !payload.test_mode ? '실접수' : '테스트 접수';
      const seen = new Set<string>();
      const fixRows = [
        ...(p.text_corrections || []).map((c) => ({ label: c.label, before: c.before, after: c.after })),
        ...Object.entries(addressRewrites)
          .filter(([field]) => !(p.text_corrections || []).some((c) => c.field === field))
          .filter(([field, row]) => String((form as unknown as Record<string, unknown>)[field] ?? '') === row.after)
          .map(([field, row]) => ({
            label: field === 'receiveaddr1' ? '주/도' : field === 'receiveaddr2' ? '시/군' : field === 'receiveaddr3' ? '상세주소' : field,
            before: row.before,
            after: row.after,
          })),
      ].filter((row) => {
        const key = `${row.label}:${row.before}:${row.after}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
      const fixes = fixRows
        .map((c) => `${c.label}: ${c.before} → ${c.after}`)
        .join('\n');
      const fixBlock = fixes ? `\n우체국에 넣을 수 있게 아래처럼 바꿉니다.\n${fixes}\n` : '';
      const ok = window.confirm(
        `${mode} 할까요?\n\n` +
          `발송인: ${p.sender_name}\n` +
          `배송: ${p.shipping_method_name} ${p.contents_label || '화물'} / ${p.countrycd}\n` +
          `수취인: ${p.recipient_name}\n` +
          `주소: ${p.recipient_addr}\n` +
          (p.contents_type === 'document'
            ? `무게: ${p.totweight}g (서류)\n`
            : `실중량: ${p.totweight}g` +
              (p.volume_weight
                ? ` · 부피중량 ${p.volume_weight.toLocaleString()}g · 적용 ${
                    p.volume_weight > p.totweight ? '부피' : '실중량'
                  } ${((p.chargeable_weight ?? p.totweight)).toLocaleString()}g`
                : '') +
              ` · ${p.boxlength}×${p.boxwidth}×${p.boxheight}cm\n`) +
          `예상요금: ${feeText}${dutyLine}${totalLine}${fixBlock}\n\n결제 없이 우체국에 바로 접수됩니다.`,
      );
      if (!ok) return;
      let result = await createOverseasShipping(token, payload);
      if (result.duplicate_guard) {
        const proceed = await ask(duplicateSubmitQuestion(result.tracking_no));
        if (!proceed) {
          if (result.id) setPrintId(result.id);
          setError(`접수하지 않았습니다. 기존 등기번호 ${result.tracking_no}`);
          return;
        }
        result = await createOverseasShipping(token, { ...payload, force_duplicate: true });
      }
      if (result.duplicate_guard) {
        if (result.id) setPrintId(result.id);
        setError(
          result.is_test
            ? `오늘 같은 수취인, 같은 내용의 테스트 접수가 있어 이번 접수는 우체국으로 나가지 않았습니다. 등기번호 ${result.tracking_no}`
            : `오늘 같은 수취인, 같은 내용으로 이미 접수된 건이 있어 이번 접수는 우체국으로 나가지 않았습니다. 등기번호 ${result.tracking_no}`,
        );
      } else {
        if (result.id) setPrintId(result.id);
        const label = result.is_test ? '테스트 접수' : '우체국 접수';
        setSuccess(`${label} 완료. 등기번호 ${result.tracking_no}${result.ems_fee ? ` · 요금 ${Number(result.ems_fee).toLocaleString()}원` : ''}. 출력서류는 아래 버튼 또는 접수목록에서 다시 인쇄할 수 있습니다.`);
        const senderName = form.sender_name || defaultSender;
        const next = emptyForm(senderName);
        setPickedRows({});
        next.sender_zipcode = form.sender_zipcode;
        next.sender_addr1 = form.sender_addr1;
        next.sender_addr2 = form.sender_addr2;
        next.sender_addr3 = form.sender_addr3;
        next.sender_tel = form.sender_tel;
        setForm(next);
        setSelectedSavedId('');
        await reloadSaved(token);
      }
    } catch (err) {
      const failure = readApiFailure(err);
      setError(failure.message);
      setFieldErrors(Object.fromEntries(failure.fieldErrors.map((row) => [row.field, row.chars])));
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <Loading text="해외배송 접수 로딩 중..." />;

  const q = nationQuery.trim().toLowerCase();
  const filteredNations = q
    ? nations.filter((n) => `${n.nationcd} ${n.nationnm} ${n.nationfn}`.toLowerCase().includes(q))
    : nations;
  const nationOptions = filteredNations.some((n) => n.nationcd === form.countrycd)
    ? filteredNations
    : nations.filter((n) => n.nationcd === form.countrycd).concat(filteredNations);

  const methodName = methods.find((m) => m.code === form.shipping_method)?.name || form.shipping_method;
  const canDocument = form.shipping_method !== 'KPACKET';
  const isDocument = canDocument && form.contents_type === 'document';
  const selectedSaved = savedAddresses.find((a) => String(a.id) === selectedSavedId);

  function setContentsType(kind: 'parcel' | 'document') {
    if (kind === 'document' && !canDocument) {
      window.alert('K-Packet은 화물만 접수할 수 있습니다.');
      return;
    }
    setForm((prev) => ({ ...prev, contents_type: kind }));
  }

  return (
    <div className="overseas-page">
      <PageHeader
        title="해외배송 접수"
        subtitle="창고에서 EMS / EMS 프리미엄 / K-Packet를 결제 없이 바로 접수합니다."
      />

      {excelHsOpen && (
        <Dialog open onOpenChange={(open) => { if (!open) setExcelHsOpen(false); }}>
          <DialogContent className="tw-w-[min(720px,calc(100vw-2rem))] tw-max-h-[85vh] tw-overflow-auto tw-rounded-lg tw-p-6 tw-shadow-xl">
            <DialogTitle className="tw-m-0 tw-text-lg tw-font-semibold">엑셀 업로드 HS코드</DialogTitle>
            <DialogDescription className="tw-mt-2 tw-text-sm tw-text-neutral-600">
              고른 HS를 파일의 모든 품목에 넣습니다. 다음에서 파일을 고르면 합포마다 우체국에 접수합니다.
            </DialogDescription>
            <div className="tw-mt-4 tw-flex tw-flex-wrap tw-gap-2">
              {EXCEL_HS_GROUPS.map((group) => (
                <button
                  key={group}
                  type="button"
                  className={group === excelHsGroup ? 'btn btn-primary' : 'btn btn-secondary'}
                  onClick={() => {
                    setExcelHsGroup(group);
                    setExcelHsId('');
                  }}
                >
                  {group}
                </button>
              ))}
            </div>
            <div className="tw-mt-3 tw-grid tw-gap-2">
              {ITEM_CATEGORIES.filter((item) => item.group === excelHsGroup && item.hs_code).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={item.id === excelHsId ? 'btn btn-primary tw-justify-start' : 'btn btn-secondary tw-justify-start'}
                  onClick={() => setExcelHsId(item.id)}
                >
                  {item.name_ko} · {item.hs_code}
                </button>
              ))}
            </div>
            <div className="tw-mt-4 tw-grid tw-grid-cols-2 tw-gap-3 sm:tw-grid-cols-3">
              <label className="tw-text-sm">
                무게(g)
                <input className="ui-control" inputMode="numeric" value={excelParcel.totweight} onChange={(e) => setExcelParcel((prev) => ({ ...prev, totweight: e.target.value }))} />
              </label>
              <label className="tw-text-sm">
                가로(cm)
                <input className="ui-control" inputMode="numeric" value={excelParcel.boxlength} onChange={(e) => setExcelParcel((prev) => ({ ...prev, boxlength: e.target.value }))} />
              </label>
              <label className="tw-text-sm">
                세로(cm)
                <input className="ui-control" inputMode="numeric" value={excelParcel.boxwidth} onChange={(e) => setExcelParcel((prev) => ({ ...prev, boxwidth: e.target.value }))} />
              </label>
              <label className="tw-text-sm">
                높이(cm)
                <input className="ui-control" inputMode="numeric" value={excelParcel.boxheight} onChange={(e) => setExcelParcel((prev) => ({ ...prev, boxheight: e.target.value }))} />
              </label>
              <label className="tw-text-sm">
                단가 USD
                <input className="ui-control" inputMode="decimal" value={excelParcel.unitPrice} onChange={(e) => setExcelParcel((prev) => ({ ...prev, unitPrice: e.target.value }))} />
              </label>
              <label className="tw-text-sm">
                환율(원/달러)
                <input className="ui-control" inputMode="decimal" value={excelParcel.krwPerUsd} onChange={(e) => setExcelParcel((prev) => ({ ...prev, krwPerUsd: e.target.value }))} />
              </label>
            </div>
            <p className="tw-mb-0 tw-mt-2 tw-text-sm tw-text-neutral-600">
              엑셀 중량과 원화 결제금액이 있으면 그 값을 씁니다. 비어 있으면 이 무게와 단가를 쓰고, 박스는 모든 합포에 같이 씁니다.
            </p>
            <div className="tw-mt-4 tw-flex tw-justify-end tw-gap-2">
              <button type="button" className="btn btn-secondary" onClick={() => setExcelHsOpen(false)}>취소</button>
              <button type="button" className="btn btn-primary" disabled={!excelHsId} onClick={proceedExcelFile}>다음</button>
            </div>
          </DialogContent>
        </Dialog>
      )}
      {chinaGuideOpen && <ChinaAddressGuideDialog onClose={() => setChinaGuideOpen(false)} />}
      {yesNoDialog}
      {error && <Alert type="error">{error}</Alert>}
      {excelFailures.length > 0 && (
        <Alert type="error">
          <div>
            <p className="tw-m-0 tw-font-semibold">접수가 안 된 행</p>
            <ul className="tw-mb-0 tw-mt-2 tw-list-disc tw-pl-5">
              {excelFailures.map((line, index) => (
                <li key={`${line}-${index}`}>{line}</li>
              ))}
            </ul>
          </div>
        </Alert>
      )}
      {success && <Alert type="success">{success}</Alert>}
      {printId && (
        <p className="tw-mt-0 tw-mx-0 tw-mb-[1rem]">
          <a href={`/overseas-print/${printId}`} className="btn btn-primary" target="_blank" rel="noreferrer">
            출력서류 인쇄
          </a>
        </p>
      )}
      {suggestion && (
        <AddressSuggestionDialog
          original={suggestion.original}
          suggested={suggestion.suggested}
          title={suggestion.title}
          suggestedLabel={suggestion.suggestedLabel}
          onKeepOriginal={() => setSuggestion(null)}
          onUseSuggested={() => {
            const nextRewrites: Record<string, { before: string; after: string }> = {};
            const pairs: Array<[string, string, string]> = [
              ['receiveaddr1', suggestion.original.addr1, suggestion.suggested.addr1],
              ['receiveaddr2', suggestion.original.addr2, suggestion.suggested.addr2],
              ['receiveaddr3', suggestion.original.addr3, suggestion.suggested.addr3],
            ];
            for (const [field, before, after] of pairs) {
              if (before && after && before !== after) nextRewrites[field] = { before, after };
            }
            setAddressRewrites((prev) => ({ ...prev, ...nextRewrites }));
            setForm((prev) => ({
              ...prev,
              receiveaddr3: suggestion.suggested.addr3 || prev.receiveaddr3,
              receiveaddr2: suggestion.suggested.addr2 || prev.receiveaddr2,
              receiveaddr1: suggestion.suggested.addr1 || prev.receiveaddr1,
              receivezipcode: suggestion.suggested.zip || prev.receivezipcode,
            }));
            setSuggestion(null);
          }}
        />
      )}
      {recipientPickerOpen && (
        <OverseasRecipientPickerModal
          items={savedAddresses}
          selectedId={selectedSavedId}
          onClose={() => setRecipientPickerOpen(false)}
          onSelect={(item) => {
            applySaved(item);
            setRecipientPickerOpen(false);
          }}
        />
      )}

      <div className="overseas-intake">
      <div>
      <Card title="접수 정보">
        <p className="text-muted tw-mb-[1rem]">
          {liveReady ? `실접수 가능 · 기본 발송지 ${senderAddr}` : `EMS 키가 없어 테스트 접수로 저장됩니다. 기본 발송지 ${senderAddr}`}
          {GMAPS_KEY ? ' · 구글 주소검색 가능' : ' · 구글 주소키 없음(직접 입력)'}
        </p>

        <FormSection title="주문 엑셀" first>
          <p className="text-muted tw-mt-0">
            합포번호가 같으면 접수 1건입니다. 관리번호는 합포번호와 따로 둡니다. 엑셀 업로드에서 HS를 고르면 그 코드로 모든 품목을 채운 뒤 합포마다 우체국에 접수합니다.
          </p>
          <div className="tw-items-center tw-flex tw-flex-wrap tw-gap-[0.5rem]">
            <input
              ref={excelInputRef}
              type="file"
              accept=".xls,.xlsx,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              className="tw-hidden"
              onChange={(e) => void handleExcelFile(e.target.files?.[0] || null)}
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={excelLoading || saving}
              onClick={openExcelUpload}
            >
              {excelLoading ? '읽는 중...' : '엑셀 업로드'}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => {
                if (!token) {
                  setError('로그인 후 양식을 받을 수 있습니다.');
                  return;
                }
                void downloadOverseasExcelTemplate(token).catch((err) => setError(parseApiError(err)));
              }}
            >
              양식 다운로드
            </button>
            {excelName && <span className="text-muted">{excelName}</span>}
          </div>
          {excelGroups.length > 0 && (
            <div className="tw-flex tw-flex-wrap tw-gap-[0.5rem] tw-mt-[0.75rem]">
              {excelGroups.map((group, index) => (
                <button
                  key={`${group.bundle_no}-${group.management_no || ''}-${index}`}
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => applyExcelGroup(group)}
                >
                  {excelGroupLabel(group)} · 품목 {group.items.length}
                </button>
              ))}
            </div>
          )}
        </FormSection>

        <FormSection title="발송인" tone="sender">
        <div className="tw-items-end tw-flex tw-flex-wrap tw-gap-[0.5rem] tw-mb-[1rem]">
          <label className="tw-flex-[1_1_240px]">
            저장된 발송인
            <select
              className="ui-control"
              value={selectedSenderId}
              onChange={(e) => {
                const item = savedSenders.find((a) => String(a.id) === e.target.value);
                if (item) applySender(item);
                else setSelectedSenderId('');
              }}
            >
              <option value="">{savedSenders.length ? '발송인을 선택하면 자동입력됩니다' : '저장된 발송인이 없습니다'}</option>
              {savedSenders.map((a) => (
                <option key={a.id} value={String(a.id)}>
                  {a.is_default ? '[기본] ' : ''}{a.label} · {a.name}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="btn btn-secondary" onClick={handleSaveSenderNow}>발송인 저장</button>
          <button type="button" className="btn btn-secondary" disabled={!selectedSenderId} onClick={handleDeleteSavedSender}>삭제</button>
          <a href="/overseas-senders" className="btn btn-secondary">목록</a>
        </div>
        <div className="ops-field-grid">
          <label>
            발송인 이름
            <input
              className="ui-control"
              value={form.sender_name || ''}
              placeholder={defaultSender}
              onChange={(e) => setForm((p) => ({ ...p, sender_name: e.target.value }))}
            />
          </label>
          <label>
            발송인 전화
            <input
              className="ui-control"
              value={form.sender_tel || ''}
              placeholder="+8210..."
              onChange={(e) => setForm((p) => ({ ...p, sender_tel: e.target.value }))}
            />
          </label>
          <label>
            발송인 우편번호
            <input
              className="ui-control"
              value={form.sender_zipcode || ''}
              onChange={(e) => setForm((p) => ({ ...p, sender_zipcode: e.target.value }))}
            />
          </label>
          <label>
            발송인 시/도
            <input
              style={styleFor('sender_addr1')}
              value={form.sender_addr1 || ''}
              onChange={(e) => { clearMark('sender_addr1'); setForm((p) => ({ ...p, sender_addr1: e.target.value })); }}
            />
            <FieldMark field="sender_addr1" />
          </label>
          <label>
            발송인 구/군
            <input
              style={styleFor('sender_addr2')}
              value={form.sender_addr2 || ''}
              onChange={(e) => { clearMark('sender_addr2'); setForm((p) => ({ ...p, sender_addr2: e.target.value })); }}
            />
            <FieldMark field="sender_addr2" />
          </label>
          <label>
            발송인 상세주소
            <input
              style={styleFor('sender_addr3')}
              value={form.sender_addr3 || ''}
              onChange={(e) => { clearMark('sender_addr3'); setForm((p) => ({ ...p, sender_addr3: e.target.value })); }}
            />
            <FieldMark field="sender_addr3" />
          </label>
          <label>
            발송인 별칭
            <input
              className="ui-control"
              value={form.save_sender_label || ''}
              placeholder="스프링풀필먼트"
              onChange={(e) => setForm((p) => ({ ...p, save_sender_label: e.target.value }))}
            />
          </label>
          <label className="tw-items-center tw-flex tw-gap-[0.5rem] tw-mt-[1.4rem]">
            <input
              type="checkbox"
              checked={!!form.save_sender}
              onChange={(e) => setForm((p) => ({ ...p, save_sender: e.target.checked }))}
            />
            접수와 함께 발송인 저장
          </label>
          <label className="tw-items-center tw-flex tw-gap-[0.5rem]">
            <input
              type="checkbox"
              checked={!!form.save_sender_default}
              onChange={(e) => setForm((p) => ({ ...p, save_sender_default: e.target.checked }))}
            />
            기본 발송인으로 지정
          </label>
        </div>
        </FormSection>

        <FormSection title="수취인" tone="recipient">
        <div className="tw-items-end tw-flex tw-flex-wrap tw-gap-[0.5rem] tw-mb-[1rem]">
          <label className="tw-flex-[1_1_260px]">
            저장된 수취인
            <button
              type="button"
              onClick={() => setRecipientPickerOpen(true)}
              style={{
                ...inputStyle,
                textAlign: 'left',
                background: '#fff',
                cursor: 'pointer',
                color: selectedSaved ? 'inherit' : 'var(--text-muted)',
              }}
            >
              {selectedSaved
                ? `${selectedSaved.is_default ? '[기본] ' : ''}${selectedSaved.label} · ${selectedSaved.countrycd} · ${selectedSaved.recipient_name}`
                : (savedAddresses.length ? '목록에서 수취인을 선택하세요' : '저장된 수취인이 없습니다')}
            </button>
          </label>
          <button type="button" className="btn btn-primary" onClick={() => setRecipientPickerOpen(true)}>목록</button>
          <button type="button" className="btn btn-secondary" onClick={handleSaveAddressNow}>수취인 저장</button>
          <button type="button" className="btn btn-secondary" disabled={!selectedSavedId} onClick={handleDeleteSaved}>삭제</button>
        </div>

        <div className="ops-field-grid">
          <label>
            배송방법
            <select
              className="ui-control"
              value={form.shipping_method}
              onChange={(e) => changeMethod(e.target.value as OverseasShippingPayload['shipping_method'])}
            >
              {(methods.length ? methods : [
                { code: 'EMS', name: 'EMS', desc: '' },
                { code: 'EMS_PREMIUM', name: 'EMS 프리미엄', desc: '' },
                { code: 'KPACKET', name: 'K-Packet', desc: '' },
              ]).map((m) => (
                <option key={m.code} value={m.code}>
                  {m.name}{m.desc ? ` · ${m.desc}` : ''}
                </option>
              ))}
            </select>
          </label>
          <label>
            국가
            <input
              className="ui-control tw-mb-[0.35rem]"
              value={nationQuery}
              placeholder="국가명·코드 검색 (예: 일본, JP)"
              onChange={(e) => setNationQuery(e.target.value)}
            />
            <select
              className="ui-control"
              value={form.countrycd}
              onChange={(e) => setForm((p) => ({ ...p, countrycd: e.target.value }))}
            >
              {nationOptions.length === 0 ? (
                <option value={form.countrycd || ''}>발송 가능 국가가 없습니다</option>
              ) : (
                nationOptions.map((n) => (
                  <option key={n.nationcd} value={n.nationcd}>
                    {n.nationnm || n.nationfn || n.nationcd} ({n.nationcd})
                  </option>
                ))
              )}
            </select>
            <span className="text-muted tw-text-[0.78rem]">
              {nationsFallback ? '우체국 국가목록을 받지 못해 임시 목록입니다.' : '우체국 API 발송가능국'} · {nations.length}개
            </span>
          </label>
          <div className="tw-col-span-full">
            <div className="tw-text-[0.85rem] tw-font-semibold tw-mb-[6px]">우편물 종류</div>
            <div className="tw-flex tw-gap-[8px]">
              <button
                type="button"
                className="btn"
                onClick={() => setContentsType('parcel')}
                style={{
                  flex: 1,
                  border: !isDocument ? '2px solid #0f172a' : '1px solid var(--border)',
                  background: !isDocument ? '#0f172a' : '#fff',
                  color: !isDocument ? '#fff' : 'inherit',
                  fontWeight: 700,
                }}
              >
                화물 (비서류)
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => setContentsType('document')}
                disabled={!canDocument}
                style={{
                  flex: 1,
                  border: isDocument ? '2px solid #0f172a' : '1px solid var(--border)',
                  background: isDocument ? '#0f172a' : '#fff',
                  color: isDocument ? '#fff' : 'inherit',
                  fontWeight: 700,
                  opacity: canDocument ? 1 : 0.45,
                }}
              >
                서류
              </button>
            </div>
            <span className="text-muted tw-text-[0.78rem]">
              {canDocument
                ? '화물·서류 요금이 다릅니다. 선택한 유형으로 접수됩니다.'
                : 'K-Packet은 화물만 가능합니다.'}
            </span>
            {!isDocument && (
              <div className="tw-mt-[10px]">
                <div className="tw-text-[0.85rem] tw-font-semibold tw-mb-[6px]">내용품 구분</div>
                <div className="tw-flex tw-gap-[8px]">
                  {([
                    ['merchandise', '상품'],
                    ['gift', '선물'],
                    ['sample', '상품견본'],
                  ] as const).map(([code, label]) => {
                    const active = (form.customs_gubun || 'merchandise') === code;
                    return (
                      <button
                        key={code}
                        type="button"
                        className="btn"
                        onClick={() => setForm((prev) => ({ ...prev, customs_gubun: code }))}
                        style={{
                          flex: 1,
                          border: active ? '2px solid #0f172a' : '1px solid var(--border)',
                          background: active ? '#0f172a' : '#fff',
                          color: active ? '#fff' : 'inherit',
                          fontWeight: 700,
                        }}
                      >
                        {label}
                      </button>
                    );
                  })}
                </div>
                <span className="text-muted tw-text-[0.78rem]">
                  우체국 접수 값 EM_gubun은 상품 Merchandise, 선물 Gift, 상품견본 Sample입니다. 미국 100달러 선물 면세는 개인 발송인만 쓰고, 회사 발송은 상품 세율입니다.
                </span>
              </div>
            )}
          </div>
          <label>
            수취인 이름 (영문)
            <input
              style={styleFor('receivename')}
              value={form.receivename}
              placeholder="Hong Gildong"
              onChange={(e) => { clearMark('receivename'); setForm((p) => ({ ...p, receivename: e.target.value })); }}
            />
            <FieldMark field="receivename" />
          </label>
          <label>
            연락처
            <input
              className="ui-control"
              value={form.receivetelno}
              placeholder="+819012345678"
              onChange={(e) => setForm((p) => ({ ...p, receivetelno: e.target.value }))}
            />
          </label>
          <label>
            이메일
            <input
              style={styleFor('receivemail')}
              value={form.receivemail}
              onChange={(e) => { clearMark('receivemail'); setForm((p) => ({ ...p, receivemail: e.target.value })); }}
            />
            <FieldMark field="receivemail" />
          </label>
          <label>
            우편번호
            <input
              className="ui-control"
              value={form.receivezipcode}
              onChange={(e) => setForm((p) => ({ ...p, receivezipcode: e.target.value }))}
              onBlur={() => void triggerAddressValidation({ silent: true })}
            />
          </label>
          <label>
            주/도 (영문){validating ? ' · 확인 중...' : ''}
            <input
              style={styleFor('receiveaddr1')}
              value={form.receiveaddr1}
              placeholder="Tokyo"
              onChange={(e) => { clearMark('receiveaddr1'); setForm((p) => ({ ...p, receiveaddr1: e.target.value })); }}
            />
            <FieldMark field="receiveaddr1" />
          </label>
          <label>
            시/군 (영문)
            <input
              style={styleFor('receiveaddr2')}
              value={form.receiveaddr2}
              placeholder="Shibuya-ku"
              onChange={(e) => { clearMark('receiveaddr2'); setForm((p) => ({ ...p, receiveaddr2: e.target.value })); }}
            />
            <FieldMark field="receiveaddr2" />
          </label>
          <div className="tw-col-span-full">
            <label>
              상세주소 (영문){GMAPS_KEY ? ' · 구글 검색' : ''}{validating ? ' · 검증 중...' : ''}
              <input
                ref={addr3Ref}
                style={styleFor('receiveaddr3')}
                value={form.receiveaddr3}
                placeholder="1-2-3 Example Street Apt 101"
                autoComplete="off"
                onChange={(e) => { clearMark('receiveaddr3'); setForm((p) => ({ ...p, receiveaddr3: e.target.value })); }}
                onBlur={() => void triggerAddressValidation({ silent: true })}
              />
              <FieldMark field="receiveaddr3" />
            </label>
            <div className="tw-items-center tw-flex tw-flex-wrap tw-gap-[0.5rem] tw-mt-[0.55rem]">
              <button
                type="button"
                className="btn btn-primary tw-min-w-[140px]"
                onClick={() => void triggerAddressValidation()}
                disabled={validating || (!GMAPS_KEY && form.countrycd !== 'CN')}
              >
                {validating ? '검증 중...' : form.countrycd === 'CN' ? '중국 주소 검증' : '구글 주소 검증'}
              </button>
              {addressHint && <span className="text-muted">{addressHint}</span>}
              {!GMAPS_KEY && form.countrycd !== 'CN' && <span className="text-muted">구글 주소키가 없어 검증할 수 없습니다.</span>}
            </div>
          </div>
          <label>
            주소록 별칭
            <input
              className="ui-control"
              value={form.save_address_label || ''}
              placeholder="일본 오사카 창고"
              onChange={(e) => setForm((p) => ({ ...p, save_address_label: e.target.value }))}
            />
          </label>
          <label className="tw-items-center tw-flex tw-gap-[0.5rem] tw-mt-[1.4rem]">
            <input
              type="checkbox"
              checked={!!form.save_address}
              onChange={(e) => setForm((p) => ({ ...p, save_address: e.target.checked }))}
            />
            접수와 함께 수취인 저장
          </label>
          <label className="tw-items-center tw-flex tw-gap-[0.5rem]">
            <input
              type="checkbox"
              checked={!!form.save_address_default}
              onChange={(e) => setForm((p) => ({ ...p, save_address_default: e.target.checked }))}
            />
            기본 수취인으로 지정
          </label>
        </div>
        </FormSection>

        <FormSection title="중량 · 사이즈">
        <div style={{
          display: 'grid',
          gridTemplateColumns: isDocument ? '1fr 1fr' : '1.2fr repeat(3, 1fr)',
          gap: '0.75rem',
        }}>
          <label>
            총중량 (g)
            <input
              type="number"
              min={1}
              className="ui-control"
              value={form.totweight || ''}
              placeholder="직접 입력"
              onChange={(e) => setForm((p) => ({ ...p, totweight: parseInt(e.target.value, 10) || 0 }))}
            />
            {isDocument && (
              <span className="text-muted tw-text-[0.78rem]">
                서류 요금은 300g~2kg 구간으로 계산됩니다
                {form.shipping_method === 'EMS_PREMIUM' ? ' · 프리미엄 서류 최대 500g' : ' · EMS 서류 최대 2kg'}
              </span>
            )}
          </label>
          {isDocument ? (
            <div className="text-muted tw-self-center tw-text-[0.85rem]">
              서류는 박스 크기·부피중량을 적용하지 않습니다.
            </div>
          ) : (
            <>
          <label>
            가로 (cm)
            <input
              type="number"
              min={1}
              className="ui-control"
              value={form.boxlength || ''}
              placeholder="직접 입력"
              onChange={(e) => setForm((p) => ({ ...p, boxlength: parseInt(e.target.value, 10) || 0 }))}
            />
          </label>
          <label>
            세로 (cm)
            <input
              type="number"
              min={1}
              className="ui-control"
              value={form.boxwidth || ''}
              placeholder="직접 입력"
              onChange={(e) => setForm((p) => ({ ...p, boxwidth: parseInt(e.target.value, 10) || 0 }))}
            />
          </label>
          <label>
            높이 (cm)
            <input
              type="number"
              min={1}
              className="ui-control"
              value={form.boxheight || ''}
              placeholder="직접 입력"
              onChange={(e) => setForm((p) => ({ ...p, boxheight: parseInt(e.target.value, 10) || 0 }))}
            />
          </label>
            </>
          )}
          <label className="tw-col-span-full">
            메모
            <input
              style={styleFor('notes')}
              value={form.notes}
              onChange={(e) => { clearMark('notes'); setForm((p) => ({ ...p, notes: e.target.value })); }}
            />
            <FieldMark field="notes" />
          </label>
        </div>
        </FormSection>
      </Card>

      </div>
      <aside className="overseas-intake-aside">
      <Card title="배송요금">
        <div style={{
          display: 'grid',
          gap: 8,
          background: quoteError && quoteFee == null ? '#fef2f2' : 'transparent',
          borderRadius: 8,
        }}>
          <button
            type="button"
            className={`fee-choice${!isDocument ? ' is-selected' : ''}`}
            onClick={() => setContentsType('parcel')}
          >
            <span>
              <span className="fee-choice-label">화물</span>
            </span>
            {quoteLoading && !quoteParcel ? (
              <span className="text-muted">조회 중</span>
            ) : quoteParcel && !quoteParcel.ok ? (
              <span className="tw-text-[#b91c1c] tw-text-[0.8rem] tw-font-semibold">{quoteParcel.error}</span>
            ) : quoteParcel?.totalFee != null ? (
              <span className="fee-choice-price">{quoteParcel.totalFee.toLocaleString()}원</span>
            ) : (
              <span className="text-muted">중량 입력</span>
            )}
          </button>
          {canDocument && (
            <button
              type="button"
              className={`fee-choice${isDocument ? ' is-selected' : ''}`}
              onClick={() => setContentsType('document')}
            >
              <span>
                <span className="fee-choice-label">서류</span>
                {quoteDocument?.ok && quoteDocument.totweight ? (
                  <span className="fee-choice-note">{quoteDocument.totweight}g 구간</span>
                ) : null}
              </span>
              {quoteLoading && !quoteDocument ? (
                <span className="text-muted">조회 중</span>
              ) : quoteDocument && !quoteDocument.ok ? (
                <span className="tw-text-[#b91c1c] tw-text-[0.8rem] tw-font-semibold">{quoteDocument.error}</span>
              ) : quoteDocument?.totalFee != null ? (
                <span className="fee-choice-price">{quoteDocument.totalFee.toLocaleString()}원</span>
              ) : (
                <span className="text-muted">중량 입력</span>
              )}
            </button>
          )}
        </div>
        {quoteLoading && quoteFee == null ? (
          <div className="tw-text-[0.9rem] tw-mt-[8px]">요금 조회 중...</div>
        ) : quoteError && quoteFee == null ? (
          <div className="tw-text-[#b91c1c] tw-font-semibold tw-mt-[8px]">{quoteError}</div>
        ) : quoteFee != null ? (
          <div className="fee-lines">
            <div className="fee-line">
              <span>우체국 배송비</span>
              <strong>{quoteFee.toLocaleString()}원</strong>
            </div>
            {quoteDuty?.dutyPrepaid && quoteDuty.depositKrw > 0 && (
              <>
                <div className="fee-line">
                  <span>
                    관세 선납
                    <span className="fee-choice-note">
                      {quoteDuty.ddpPath === 'premium' ? 'FedEx' : '우체국'}
                      {quoteDuty.estimateUsd > 0 ? ` · USD ${quoteDuty.estimateUsd.toFixed(2)}` : ''}
                    </span>
                  </span>
                  <strong>{quoteDuty.depositKrw.toLocaleString()}원</strong>
                </div>
                {quoteDuty.formula?.length ? (
                  quoteDuty.formula.map((row) => (
                    <div className={`fee-line is-sub${row.label === '청구액' ? ' is-ddp-final' : ''}`} key={row.label}>
                      <span>
                        {row.label}
                        {row.expr ? <span className="fee-choice-note">{row.expr}</span> : null}
                      </span>
                      <strong>{row.value}</strong>
                    </div>
                  ))
                ) : null}
              </>
            )}
            {quoteDuty?.showsLocalEstimate && (
              <>
                <div className="fee-line">
                  <span>
                    현지 세금 예비
                    <span className="fee-choice-note">합계 제외</span>
                  </span>
                  <strong>{(quoteDuty.localEstimateKrw || 0).toLocaleString()}원</strong>
                </div>
                {quoteDuty.formula?.map((row) => (
                  <div className="fee-line is-sub" key={row.label}>
                    <span>
                      {row.label}
                      {row.expr ? <span className="fee-choice-note">{row.expr}</span> : null}
                    </span>
                    <strong>{row.value}</strong>
                  </div>
                ))}
              </>
            )}
            {quoteDuty?.collectionNote && (
              <div className="text-muted tw-text-[0.8rem]">{quoteDuty.collectionNote}</div>
            )}
            {quoteDuty?.ineligibleReason && (
              <div className="tw-text-[#b45309] tw-text-[0.8rem] tw-font-semibold">
                {quoteDuty.ineligibleReason}
              </div>
            )}
            {quoteDuty && ['US', 'GB'].includes(form.countrycd) && !(quoteDuty.dutyPrepaid || quoteDuty.ineligibleReason || quoteDuty.showsLocalEstimate || quoteDuty.collectionNote) && (
              <div className="text-muted tw-text-[0.8rem]">
                신고가액을 입력하면 관세 선납이 나옵니다.
              </div>
            )}
            <div className="fee-line is-total">
              <span>합계</span>
              <strong>{(quoteTotal ?? quoteFee).toLocaleString()}원</strong>
            </div>
            <div className="fee-meta">
              {isDocument ? '서류' : '화물'} · {methodName} · {form.countrycd} · 실중량 {form.totweight}g
              {!isDocument && quoteVolume ? (
                <>
                  <br />
                  부피중량 {quoteVolume.toLocaleString()}g ·{' '}
                  <span className={(quoteChargeable ?? form.totweight) > form.totweight ? 'fee-meta-volume' : 'fee-meta-actual'}>
                    적용 {(quoteChargeable ?? form.totweight) > form.totweight ? '부피' : '실중량'} {(quoteChargeable ?? form.totweight).toLocaleString()}g
                  </span>
                </>
              ) : null}
              <br />
              {quoteLive ? '우체국 요금' : '테스트 요금'} · 후납 · 고객 결제 없음
            </div>
          </div>
        ) : (
          <div className="text-muted tw-mt-[8px]">중량을 입력하면 우체국 요금이 표시됩니다.</div>
        )}
      </Card>

      <Card title="접수">
        {liveReady && isAdmin && (
          <label className="tw-items-center tw-flex tw-gap-[0.5rem] tw-mb-[0.75rem]">
            <input
              type="checkbox"
              checked={!!form.test_mode}
              onChange={(e) => setForm((p) => ({ ...p, test_mode: e.target.checked }))}
            />
            테스트 접수 (우체국에 실제 신청하지 않음)
          </label>
        )}
        <div className="tw-flex tw-flex-col tw-gap-[0.55rem]">
          <button type="button" className="btn btn-primary tw-w-full" onClick={handleSubmit} disabled={saving}>
            {saving ? '접수 중...' : liveReady && !(isAdmin && form.test_mode) ? '해외배송 접수' : '테스트 접수'}
          </button>
          <div className="fee-links">
            <a href="/overseas-shipping-list" className="btn btn-secondary">접수목록</a>
            <a href="/overseas-senders" className="btn btn-secondary">발송인</a>
            <a href="/overseas-recipients" className="btn btn-secondary">수취인</a>
            <a href="/overseas-hs-codes" className="btn btn-secondary">HS코드</a>
          </div>
        </div>
      </Card>
      </aside>
      </div>

      <Card title="세관 인보이스">
        <p className="text-muted tw-mb-[0.75rem]">
          {isDocument
            ? '서류도 내용품명(영문)을 입력하세요. 예: Documents. '
            : '제품명은 주문 상품이고, 품목은 HS 품목입니다. 한글·영문·HS 6자리로 검색합니다. '}
          체크한 행에는 칸마다 같은 값을 한 번에 넣을 수 있고, 고른 행은 한 번에 지울 수 있습니다.{' '}
          <a href="/overseas-hs-codes">HS코드 목록</a>
        </p>
        <div className="overseas-invoice-scroll">
          <table className="overseas-invoice-table">
            <colgroup>
              <col style={{ width: '2.4rem' }} />
              <col style={{ width: '18%' }} />
              <col style={{ width: '24%' }} />
              <col style={{ width: '8%' }} />
              <col style={{ width: '10%' }} />
              <col style={{ width: '12%' }} />
              <col style={{ width: '9%' }} />
              <col style={{ width: '14%' }} />
            </colgroup>
            <thead>
              <tr>
                <th>
                  <input
                    type="checkbox"
                    aria-label="인보이스 행 전체 선택"
                    checked={form.items.length > 0 && form.items.every((_, i) => pickedRows[i])}
                    onChange={(e) => {
                      const on = e.target.checked;
                      setPickedRows(Object.fromEntries(form.items.map((_, i) => [i, on])));
                    }}
                  />
                </th>
                <th>제품명</th>
                <th>품목</th>
                <th>수량</th>
                <th>단가 USD</th>
                <th>HS코드</th>
                <th>원산지</th>
                <th />
              </tr>
              <tr className="overseas-invoice-bulk">
                <td />
                <td>
                  <div className="overseas-bulk-cell">
                    <input className="ui-control" aria-label="제품명 일괄" value={bulkItem.product_name} placeholder="같은 제품명" onChange={(e) => setBulkItem((p) => ({ ...p, product_name: e.target.value }))} />
                    <button type="button" className="btn btn-secondary" onClick={applyBulkProduct}>넣기</button>
                  </div>
                </td>
                <td>
                  <div className="overseas-bulk-cell">
                    <input
                      className="ui-control"
                      aria-label="품목 일괄"
                      value={bulkItem.name_en}
                      placeholder="같은 HS 품목"
                      onFocus={() => setBulkHsOpen(true)}
                      onChange={(e) => {
                        setBulkItem((p) => ({ ...p, name_en: e.target.value }));
                        setBulkHsOpen(true);
                      }}
                    />
                    <button type="button" className="btn btn-secondary" onClick={applyBulkName}>넣기</button>
                  </div>
                  <HsMenu
                    items={bulkHsOpen ? searchItemCategories(bulkItem.name_en, savedHs).slice(0, 12) : []}
                    activeName={bulkItem.name_en}
                    onPick={(cat) => {
                      setBulkItem((p) => ({
                        ...p,
                        name_en: cat.name_en,
                        hs_code: cat.hs_code || p.hs_code,
                        origin_country: cat.origin_country || p.origin_country,
                      }));
                      setBulkHsOpen(false);
                    }}
                  />
                </td>
                <td>
                  <div className="overseas-bulk-cell">
                    <input className="ui-control" aria-label="수량 일괄" type="number" min={1} value={bulkItem.quantity} placeholder="수량" onChange={(e) => setBulkItem((p) => ({ ...p, quantity: e.target.value }))} />
                    <button type="button" className="btn btn-secondary" onClick={applyBulkQuantity}>넣기</button>
                  </div>
                </td>
                <td>
                  <div className="overseas-bulk-cell">
                    <input className="ui-control" aria-label="단가 일괄" type="number" min={0.01} step="0.01" value={bulkItem.unit_price_usd} placeholder="USD" onChange={(e) => setBulkItem((p) => ({ ...p, unit_price_usd: e.target.value }))} />
                    <button type="button" className="btn btn-secondary" onClick={applyBulkPrice}>넣기</button>
                  </div>
                </td>
                <td>
                  <div className="overseas-bulk-cell">
                    <input className="ui-control" aria-label="HS 일괄" value={bulkItem.hs_code} placeholder="6자리" onChange={(e) => setBulkItem((p) => ({ ...p, hs_code: e.target.value.replace(/\D/g, '') }))} />
                    <button type="button" className="btn btn-secondary" onClick={applyBulkHs}>넣기</button>
                  </div>
                </td>
                <td>
                  <div className="overseas-bulk-cell">
                    <input className="ui-control" aria-label="원산지 일괄" value={bulkItem.origin_country} placeholder="KR" onChange={(e) => setBulkItem((p) => ({ ...p, origin_country: e.target.value }))} />
                    <button type="button" className="btn btn-secondary" onClick={applyBulkOrigin}>넣기</button>
                  </div>
                </td>
                <td>
                  <button type="button" className="btn btn-secondary" onClick={deletePickedRows}>선택 삭제</button>
                </td>
              </tr>
            </thead>
            <tbody>
              {form.items.map((item, i) => {
                const q = hsQuery[i] ?? '';
                const matches = (hsMatches[i] || searchItemCategories(q || item.name_en || item.hs_code || '', savedHs)).slice(0, 12);
                return (
                  <tr key={i}>
                    <td>
                      <input
                        type="checkbox"
                        aria-label={`${i + 1}행 선택`}
                        checked={!!pickedRows[i]}
                        onChange={(e) => setPickedRows((prev) => ({ ...prev, [i]: e.target.checked }))}
                      />
                    </td>
                    <td>
                      <input style={styleFor(`items.${i}.product_name`)} aria-label={`${i + 1}행 제품명`} value={item.product_name || ''} placeholder="주문 상품명" onChange={(e) => { clearMark(`items.${i}.product_name`); updateItem(i, { product_name: e.target.value }); }} />
                      <FieldMark field={`items.${i}.product_name`} />
                    </td>
                    <td>
                      <input
                        style={styleFor(`items.${i}.name_en`)}
                        aria-label={`${i + 1}행 품목`}
                        value={item.name_en}
                        placeholder="의류, Clothing, 610910"
                        onFocus={() => searchHs(i, q || item.name_en || item.hs_code || '')}
                        onChange={(e) => {
                          clearMark(`items.${i}.name_en`);
                          updateItem(i, { name_en: e.target.value });
                          searchHs(i, e.target.value);
                          const hit = [...savedHs, ...ITEM_CATEGORIES].find((c) => c.name_en.toLowerCase() === e.target.value.toLowerCase());
                          if (hit?.hs_code) updateItem(i, { name_en: e.target.value, hs_code: hit.hs_code, origin_country: hit.origin_country || item.origin_country });
                        }}
                      />
                      <FieldMark field={`items.${i}.name_en`} />
                      {hsOpen === i && (
                        <HsMenu items={matches} activeName={item.name_en} onPick={(cat) => pickCategory(i, cat)} />
                      )}
                    </td>
                    <td>
                      <input className="ui-control" aria-label={`${i + 1}행 수량`} type="number" min={1} value={item.quantity} onChange={(e) => updateItem(i, { quantity: parseInt(e.target.value, 10) || 1 })} />
                    </td>
                    <td>
                      <input className="ui-control" aria-label={`${i + 1}행 단가`} type="number" min={0.01} step="0.01" value={item.unit_price_usd || ''} placeholder="USD" onChange={(e) => updateItem(i, { unit_price_usd: parseFloat(e.target.value) || 0 })} />
                    </td>
                    <td>
                      <input
                        className="ui-control"
                        aria-label={`${i + 1}행 HS코드`}
                        value={item.hs_code || ''}
                        placeholder="6자리"
                        onFocus={() => searchHs(i, item.hs_code || q || item.name_en || '')}
                        onChange={(e) => {
                          const hs = e.target.value.replace(/\D/g, '');
                          updateItem(i, { hs_code: hs });
                          searchHs(i, hs);
                          const hit = [...savedHs, ...ITEM_CATEGORIES].find((c) => c.hs_code === hs);
                          if (hit) updateItem(i, { hs_code: hs, name_en: item.name_en || hit.name_en });
                        }}
                      />
                    </td>
                    <td>
                      <input className="ui-control" aria-label={`${i + 1}행 원산지`} value={item.origin_country || ''} placeholder="KR" onChange={(e) => updateItem(i, { origin_country: e.target.value })} />
                    </td>
                    <td>
                      <div className="overseas-row-actions">
                        <button type="button" className="btn btn-secondary" onClick={() => handleSaveHs(i)}>HS 저장</button>
                        <button type="button" className="btn btn-secondary" disabled={form.items.length <= 1} onClick={() => deleteItemRow(i)}>삭제</button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <button type="button" className="btn btn-secondary tw-mt-[0.75rem]" onClick={() => setForm((p) => ({ ...p, items: [...p.items, newItem()] }))}>
          품목 추가
        </button>
      </Card>
    </div>
  );
}
