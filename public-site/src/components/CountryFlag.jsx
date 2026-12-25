import { Globe } from 'lucide-react';

const COUNTRIES = { '🇳🇱': 'NL', '🇩🇪': 'DE', '🇫🇮': 'FI', '🇷🇺': 'RU', '🇮🇹': 'IT' };

export default function CountryFlag({ flag }) {
  const country = COUNTRIES[flag];
  return country
    ? <span className="cabinet-flag" data-country={country} aria-hidden="true" />
    : <Globe className="shrink-0" size={24} aria-hidden="true" />;
}
