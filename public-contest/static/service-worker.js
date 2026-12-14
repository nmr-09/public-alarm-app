self.addEventListener('push', (event) => {
    let payload = {};
    try { payload = event.data ? event.data.json() : {}; } catch (_) {}
    event.waitUntil(self.registration.showNotification(payload.title || '起床チェックイン', {
        body: payload.body || '問題に回答してチェックインを完了してください。',
        icon: '/static/images/nidoneeru.png',
        tag: 'alarm-checkin',
        renotify: true,
        data: { url: payload.url || '/' }
    }));
});

self.addEventListener('notificationclick', (event) => {
    event.notification.close();
    const target = new URL(event.notification.data?.url || '/', self.location.origin).href;
    event.waitUntil(clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
        for (const client of windows) {
            if (new URL(client.url).origin === self.location.origin) return client.focus().then(() => client.navigate(target));
        }
        return clients.openWindow(target);
    }));
});
