// "Support this site": contributions to Araval Technologies through a Razorpay Payment Page (docs/deploy.md).
//
//   NEXT_PUBLIC_SUPPORT_URL unset (or not an https address on razorpay.com, rzp.io or razorpay.me)
//       SUPPORT_ON is false: /support/ says contributions are coming soon, and neither the footer link nor the line at
//       the end of reading pages is shown.
//   set  the footer of every page links /support/, reading pages (the ones in AD_PAGES, src/lib/ads.ts) end with one
//       line pointing there, and the page's "Contribute" button opens this address.
// Nothing about a payment passes through this site: Razorpay's page takes it.
export const SUPPORT_URL = (process.env.NEXT_PUBLIC_SUPPORT_URL ?? '').trim();
export const SUPPORT_ON = /^https:\/\/(?:rzp\.io|razorpay\.me|(?:[a-z0-9-]+\.)*razorpay\.com)\/[^\s"'<>]+$/.test(SUPPORT_URL);
