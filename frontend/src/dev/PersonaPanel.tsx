/**
 * DEMO KONTROLÜ — ÜRÜNÜN PARÇASI DEĞİL.
 *
 * Gerçek üründe müşteri profili çekirdek bankacılıktan gelir ve kullanıcı
 * SEÇMEZ. Persona seçici yalnızca sunum içindir: aynı fotoğrafla karar
 * motorunun farklı sonuçlarını (uygun / limit artırımı / dürüst ret)
 * gösterebilmek için.
 *
 * Bu yüzden `.app` ağacının içinde değil, sahnenin kenarındaki rayda durur —
 * ekranın ortasındaki ürün gerçekte sevk edilecek hâliyle görünsün.
 */

import { LimitRing } from "../components/LimitRing";
import { formatTL } from "../format";
import type { UserProfile } from "../types/contract";

interface Props {
  profiles: UserProfile[];
  activeId: string;
  disabled: boolean;
  /** Sohbet başladı: profil bu oturum boyunca sabit (bkz. App.handleNewSession). */
  locked: boolean;
  onSelect: (profileId: string) => void;
}

export function PersonaPanel({ profiles, activeId, disabled, locked, onSelect }: Props) {
  if (profiles.length === 0) return null;

  const secili = profiles.find((p) => p.profileId === activeId) ?? profiles[0];
  /* Tek profil varsa (mock mod) seçim yapılacak bir şey yok; liste okunur
     kalır ama tıklanmaz — çalışıyormuş gibi görünüp hiçbir şeyi
     değiştirmemesi en kötü seçenek. */
  const tekProfil = profiles.length < 2;
  const secilemez = disabled || tekProfil || locked;

  return (
    <section className="lab__panel">
      <div className="lab__head">
        <h2 className="lab__title">Müşteri profili</h2>
        {locked && (
          <span className="lab__lock" title="Sohbet başladı; profil bu oturumda sabit">
            kilitli
          </span>
        )}
      </div>
      <p className="lab__hint">
        {tekProfil
          ? "Mock modda tek persona var; diğerleri backend'den gelir."
          : "Gerçek üründe profil bankadan gelir, seçilmez. Persona yalnızca demo için."}
      </p>

      {/* Oturum ortasında profil değişince ilk turların kararı bir kişiye,
          sonrakiler başkasına ait oluyordu. Sunucu da aynı kuralı uyguluyor
          (routers/chat.py): sonradan gelen profileId yok sayılır. */}
      {locked && (
        <p className="lab__note">
          Sohbet başladı, profil bu oturum boyunca sabit. Değiştirmek için sağdaki
          <strong> Yeni oturum başlat</strong> düğmesini kullan.
        </p>
      )}

      <ul className="lab__list" role="list">
        {profiles.map((p) => {
          const aktif = p.profileId === secili.profileId;
          return (
            <li key={p.profileId}>
              <button
                type="button"
                className={`persona${aktif ? " persona--active" : ""}`}
                /* Uzun adlar dar rayda kısalıyor; tamamı ve notu üstüne gelince. */
                title={[p.displayName, p.segment, p.note].filter(Boolean).join(" — ")}
                aria-pressed={aktif}
                disabled={secilemez}
                onClick={() => onSelect(p.profileId)}
              >
                <LimitRing available={p.availableLimit} total={p.totalLimit} />
                <span className="persona__who">
                  <span className="persona__name">{p.displayName}</span>
                  {/* Ad tek başına kimin ne gösterdiğini anlatmıyor; uzmanlık
                      etiketi personayı sunumda ayırt edilebilir kılıyor. */}
                  {p.segment && <span className="persona__segment">{p.segment}</span>}
                </span>
                <span className="persona__limit">{formatTL(p.availableLimit)}</span>
              </button>
            </li>
          );
        })}
      </ul>

      {secili.note && <p className="lab__note">{secili.note}</p>}

      {/* Seçili personanın karar motoruna giren sayıları. Üründe bunlar
          kullanıcıya böyle dökülmez; burada eşiklerin neden öyle çıktığını
          sunum sırasında açıklayabilmek için duruyor. */}
      <dl className="lab__stats">
        <div className="lab__stat">
          <dt>Aylık gelir</dt>
          <dd>{formatTL(secili.monthlyIncome)}</dd>
        </div>
        <div className="lab__stat">
          <dt>Aylık gider</dt>
          <dd>{formatTL(secili.monthlyExpenses)}</dd>
        </div>
        <div className="lab__stat">
          <dt>Mevcut taksit</dt>
          <dd>{formatTL(secili.existingMonthlyDebt)}</dd>
        </div>
        <div className="lab__stat">
          <dt>Nefes payı</dt>
          <dd>{formatTL(secili.disposableIncome)}</dd>
        </div>
        <div className="lab__stat">
          <dt>Artırım kapasitesi</dt>
          <dd>{formatTL(secili.maxLimitIncrease)}</dd>
        </div>
      </dl>
    </section>
  );
}
