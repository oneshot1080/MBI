const fallbackTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone;

export const profileTimezone = (value?: string) => value && value !== 'unknown' ? value : fallbackTimezone;

export const formatTimestamp = (value: string, timezone?: string) => new Intl.DateTimeFormat('vi-VN', {
  timeZone: profileTimezone(timezone), day: '2-digit', month: '2-digit', year: 'numeric',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
}).format(new Date(value));

export const formatClock = (value: string, timezone?: string) => new Intl.DateTimeFormat('vi-VN', {
  timeZone: profileTimezone(timezone), hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
}).format(new Date(value));

const dateParts = (value: Date, timezone: string) => Object.fromEntries(
  new Intl.DateTimeFormat('en-US', {
    timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(value).filter((part) => part.type !== 'literal').map((part) => [part.type, part.value]),
);

export const profileDayStart = (now: Date, timezone?: string) => {
  const parts = dateParts(now, profileTimezone(timezone));
  const midnight = Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day));
  const offset = Date.UTC(Number(parts.year), Number(parts.month) - 1, Number(parts.day), Number(parts.hour), Number(parts.minute), Number(parts.second)) - now.getTime();
  return new Date(midnight - offset);
};
