import type { PendingNotification } from "../types/contract";

interface Props {
  notification: PendingNotification;
  onOpen: () => void;
  onDismiss: () => void;
}

/**
 * Yarım kalan sohbet bildirimi.
 *
 * Brief'in bildirim etiği kuralı: tek seferlik ve kapatılabilir. Tek seferlik
 * olması backend'de garanti altında (oturum bir kez bildirilir); kapatma da
 * sunucuya iletilir, sadece arayüzde gizlenmez.
 */
export function NotificationBanner({ notification, onOpen, onDismiss }: Props) {
  return (
    <div className="notice" role="status">
      <div className="notice__body">
        <p className="notice__title">{notification.title}</p>
        <p className="notice__text">{notification.body}</p>
      </div>
      <div className="notice__actions">
        <button type="button" className="btn btn--primary" onClick={onOpen}>
          Devam et
        </button>
        <button
          type="button"
          className="notice__close"
          aria-label="Bildirimi kapat"
          onClick={onDismiss}
        >
          ✕
        </button>
      </div>
    </div>
  );
}
