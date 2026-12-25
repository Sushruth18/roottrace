import { useState } from 'react'

import { EndCrack } from '@/components/landing/Crack'
import { BrokenShop, OpenShop } from '@/components/landing/Shop'
import { PRODUCT_NAME } from '@/lib/brand'

/**
 * "You close the crack": the button heals the crack from the bottom up, then the shop straightens and opens;
 * pressed again, it breaks at once. It only plays this drawing: nothing is sent anywhere. The words change at
 * once, inside a status region, so a screen reader hears the result.
 */
export function CloseTheCrack() {
  const [closed, setClosed] = useState(false)
  return (
    <div className="land-end" data-closed={closed}>
      <section className="land-scene">
        <div className="land-col pt-[104px]">
          <div className="land-scene-text land-stack">
            <div role="status" className="land-stack">
              <h2 className="land-title land-title-xl">{closed ? 'Solid ground again.' : 'You close the crack.'}</h2>
              <p className="land-lead land-hold">
                {closed ? (
                  'The crack closed from the bottom up. The old version is back, the shop passed its health checks, and a person made the decision.'
                ) : (
                  <>
                    Fix the bottom, and the rest holds. <span translate="no">{PRODUCT_NAME}</span> suggests going back
                    to the last version of Payments that worked, and does a trial run that changes nothing. The real fix
                    waits for a person to say yes.
                  </>
                )}
              </p>
              <p className="sr-only">
                {closed ? 'The shop stands straight again and is open.' : 'The shop is still split in two and closed.'}
              </p>
            </div>
            <button type="button" className="land-btn" onClick={() => setClosed(!closed)}>
              {closed ? 'Break it again' : 'Approve the fix'}
            </button>
          </div>
        </div>
        <div className="land-ground land-ground-left" />
        <div className="land-shop" aria-hidden="true">
          <div className="land-shop-broken">
            <BrokenShop />
          </div>
          <div className="land-shop-open">
            <OpenShop />
          </div>
        </div>
        <div className="land-ground land-ground-right" />
      </section>
      <div className="land-strip" aria-hidden="true">
        <div className="land-layer-1">
          <span>Front door</span>
        </div>
        <div className="land-layer-2">
          <span>Orders</span>
        </div>
        <div className="bg-(--rt-land-layer-3)">
          <span>Payments</span>
        </div>
        <EndCrack />
      </div>
    </div>
  )
}
