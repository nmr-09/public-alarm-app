function decodeKey(value) {
    const padding = '='.repeat((4 - value.length % 4) % 4);
    const base64 = (value + padding).replace(/-/g, '+').replace(/_/g, '/');
    return Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
}

export function initializePushNotifications() {
    const button = document.getElementById('push-subscribe-btn');
    const status = document.getElementById('push-status');
    if (!button || !status) return;
    button.addEventListener('click', async () => {
        button.disabled = true;
        try {
            if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
                throw new Error('このブラウザーはプッシュ通知に対応していません。');
            }
            const permission = await Notification.requestPermission();
            if (permission !== 'granted') throw new Error('通知が許可されませんでした。');
            const registration = await navigator.serviceWorker.register('/service-worker.js');
            const keyResponse = await fetch('/push/vapid-public-key');
            if (!keyResponse.ok) throw new Error('プッシュ通知の設定がサーバーにありません。');
            const { public_key: publicKey } = await keyResponse.json();
            let subscription = await registration.pushManager.getSubscription();
            if (!subscription) subscription = await registration.pushManager.subscribe({
                userVisibleOnly: true,
                applicationServerKey: decodeKey(publicKey)
            });
            const response = await fetch('/push/subscribe', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(subscription)
            });
            if (!response.ok) {
                const result = await response.json().catch(() => ({}));
                const messages = {
                    400: '通知情報が正しくありません。ページを再読み込みして、もう一度お試しください。',
                    401: 'ログイン状態を確認して、もう一度お試しください。',
                    503: 'プッシュ通知がサーバーに設定されていません。'
                };
                throw new Error(messages[response.status] || result.error || `通知の登録に失敗しました（HTTP ${response.status}）。`);
            }
            status.textContent = 'プッシュ通知が有効になりました。';
            button.textContent = 'プッシュ通知を有効化済み';
            const summary = document.getElementById('push-summary');
            if (summary) summary.textContent = 'プッシュ通知 有効';
        } catch (error) {
            status.textContent = error.message || '通知を有効にできませんでした。';
            button.disabled = false;
        }
    });
}
