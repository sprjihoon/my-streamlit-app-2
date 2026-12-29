'use client';

import { changedTileKeys, levelDelta, locationTiles, moveKind, stopKey, type RouteMove } from '@/lib/picking/location';
import type { PickingSnapshot, RouteInfo } from '@/lib/picking/types';

const MOVE_LABEL: Record<RouteMove, string> = {
  same_cell: '같은 칸',
  same_level: '옆 칸',
  same_rack: '단 이동',
  same_aisle: '다음 랙',
  same_floor: '다음 열',
  next_floor: '층 이동',
  missing: '위치 확인',
  unknown: '다음 위치',
  last: '마지막',
};

function resolveRoute(snap: PickingSnapshot): RouteInfo | null {
  if (!snap.product) return null;
  if (snap.route) return snap.route;
  const nextLoc = snap.next?.location ?? null;
  return {
    move: moveKind(snap.product.recommendedLocation, snap.next ? nextLoc : null),
    levelDelta: levelDelta(snap.product.recommendedLocation, nextLoc),
    upcoming: [
      {
        name: snap.product.name,
        location: snap.product.recommendedLocation,
        qty: snap.progress.total,
        stop: stopKey(snap.product.recommendedLocation),
      },
      ...(snap.next
        ? [
            {
              name: snap.next.name,
              location: snap.next.location,
              qty: snap.next.qty ?? 0,
              stop: stopKey(snap.next.location),
            },
          ]
        : []),
    ],
  };
}

function moveText(route: RouteInfo): string {
  if (route.move === 'same_rack' && route.levelDelta > 0) return '단 올림';
  if (route.move === 'same_rack' && route.levelDelta < 0) return '단 내림';
  return MOVE_LABEL[route.move];
}

function TileRow({
  location,
  changed,
  tone,
}: {
  location: string;
  changed?: Set<string>;
  tone: 'now' | 'next';
}) {
  return (
    <div className={`wp-route-tiles is-${tone}`}>
      {locationTiles(location).map((tile) => (
        <div key={tile.key} className={`wp-route-tile${changed?.has(tile.key) ? ' is-changed' : ''}`}>
          <span>{tile.label}</span>
          <b>{tile.value}</b>
        </div>
      ))}
    </div>
  );
}

export function RouteGuide({ snap }: { snap: PickingSnapshot }) {
  const route = resolveRoute(snap);
  if (!snap.product || !route) return null;
  const currentLoc = snap.product.recommendedLocation;
  const nextLoc = snap.next?.location ?? '';
  const changed = snap.next ? changedTileKeys(currentLoc, nextLoc) : new Set<string>();
  const currentQty = snap.progress.total;
  const nextQty = snap.next?.qty ?? route.upcoming[1]?.qty ?? 0;

  return (
    <div className="wp-route" data-testid="route-guide" data-move={route.move}>
      <div className="wp-route-main">
        <div className="wp-route-side">
          <div className="wp-route-kicker">현재</div>
          <TileRow location={currentLoc} tone="now" />
          <div className="wp-route-qty" data-testid="route-current-qty">
            {currentQty}개
          </div>
        </div>
        <div className={`wp-route-move is-${route.move}`} data-testid="route-move">
          <span className="wp-route-arrow" aria-hidden>
            {route.move === 'last' ? '●' : route.move === 'same_rack' && route.levelDelta < 0 ? '↓' : route.move === 'same_rack' && route.levelDelta > 0 ? '↑' : '→'}
          </span>
          <b>{moveText(route)}</b>
        </div>
        <div className="wp-route-side is-next">
          <div className="wp-route-kicker">다음</div>
          {snap.next ? (
            <>
              <TileRow location={nextLoc} changed={changed} tone="next" />
              <div className="wp-route-qty" data-testid="route-next-qty">
                {nextQty}개
              </div>
            </>
          ) : (
            <div className="wp-route-last">마지막 상품</div>
          )}
        </div>
      </div>
      <div className="wp-route-stops" data-testid="route-stops">
        {route.upcoming.map((stop, index) => {
          const prev = route.upcoming[index - 1];
          const gap = prev && prev.stop !== stop.stop;
          return (
            <span
              key={`${stop.location}-${stop.name}-${index}`}
              className={`wp-route-stop${index === 0 ? ' is-now' : ''}${gap ? ' is-gap' : ''}`}
            >
              {stop.location.trim() || '위치 없음'} · {stop.qty}
            </span>
          );
        })}
      </div>
    </div>
  );
}
