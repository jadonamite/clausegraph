import type { Metadata, Viewport } from 'next';
import type { ReactNode } from 'react';
import '../ui/kit/pill-button.css';
import '../ui/tokens.css';
import '../ui/clause.css';

export const metadata: Metadata = {
  title: 'ClauseGraph',
  description: 'Ask the contract library a question. Get the clauses that answer it, as worded on any date.',
};

export const viewport: Viewport = {
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#f3f7fe' },
    { media: '(prefers-color-scheme: dark)', color: '#101a2b' },
  ],
  width: 'device-width',
  initialScale: 1,
  viewportFit: 'cover',
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preload" href="/fonts/Switzer-Variable.woff2" as="font" type="font/woff2" crossOrigin="" />
      </head>
      <body>{children}</body>
    </html>
  );
}
