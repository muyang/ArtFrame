'use client';
/** A website page from its blocks: the galaxy homepage when the first shown block is the galaxy, else the store layout. */
import {pagePath, PageDoc} from '@/lib/website';

export {pagePath};
import Landing from '../landing/landing';
import Blocks from './blocks';
import StoreShell from './store-shell';


export default function StorePage({page, slug}: {page: PageDoc; slug: string}) {
  const blocks = page.blocks.filter(b => !b.hidden);
  if (blocks[0]?.type === 'galaxy') return <Landing block={blocks[0]} rest={blocks.slice(1)}/>;
  return <StoreShell current={pagePath(slug)}><Blocks blocks={blocks}/></StoreShell>;
}
