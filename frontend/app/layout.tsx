import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import './globals.css';
export const metadata: Metadata = {title:'RepoMind AI | UBIX',description:'Explore public GitHub repositories with source-grounded developer intelligence.'};
export default function Layout({children}:{children:ReactNode}) {return <html lang="en"><body>{children}</body></html>}