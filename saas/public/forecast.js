export function projectedDays(a, p, daysElapsed) {
    return a.used > 0 ? Math.max(0, Math.floor((p.quota + a.bonus - a.used) * daysElapsed / a.used)) : null;
}
