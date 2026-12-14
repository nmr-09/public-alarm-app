/** Server-authoritative mascot presentation. Polling never triggers celebrations. */
let current = null;
export function updateGrowth(growth) {
    if (!growth) return;
    // EXP is monotonic under the current rules; ignore an older in-flight poll.
    if (current && growth.level * 100 + growth.experience < current.level * 100 + current.experience) return;
    current = growth;
    document.querySelectorAll('[data-growth-image]').forEach(img => {
        if (img.getAttribute('src') !== growth.image) img.src = growth.image;
        img.alt = growth.name;
        img.onerror = () => { img.onerror = null; img.src = '/static/images/nidoneeru.png'; };
    });
    const texts = { level: growth.level, exp: growth.experience, name: growth.name,
        next: growth.next_evolution_level ? `次の進化まであと ${growth.next_evolution_level - growth.level} レベル` : '最終進化に到達！' };
    Object.entries(texts).forEach(([key, value]) => document.querySelectorAll(`[data-growth-${key}]`).forEach(el => { el.textContent = value; }));
    document.querySelectorAll('[data-growth-progress]').forEach(el => { el.value = growth.experience; });
}
export function showGrowthResult(result) {
    updateGrowth(result.nidoneeru);
    const dialog = document.getElementById('growth-result');
    document.getElementById('growth-result-title').textContent = result.evolved ? 'にどねーるが進化した！' : result.leveled_up ? `Lv.${result.nidoneeru.level} になった！` : result.completed ? '起床確認完了！' : result.checkin_scheduled ? '3分後にもう一度確認します' : '確認を予約できませんでした';
    document.getElementById('growth-result-message').textContent = result.completed ? result.experience_gained ? `+${result.experience_gained} EXP` : '今日の記録は確定済みです。' : result.checkin_scheduled ? '次の二度寝確認まで完了すると経験値を獲得できます。' : 'ホームからアラームをオンにし直してください。';
    dialog.classList.toggle('evolved', Boolean(result.evolved));
    if (!dialog.open) dialog.showModal();
}
updateGrowth(JSON.parse(document.getElementById('nidoneeru-state')?.textContent || 'null'));
