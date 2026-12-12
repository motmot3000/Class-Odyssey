/* Beta support settings: "buy the developer a coffee".
 * The teacher picks an amount, then a payment method. Each method maps an
 * amount id to a public payment URL (Stripe Payment Link, TWINT, PayPal).
 * A method without URLs still shows its button, marked "coming soon".
 * Payment links are public URLs, not secrets. */

export const SUPPORT = {
  currency: "CHF",
  amounts: [
    { id: "breakfast", amount: 5 }
  ],
  defaultAmount: "breakfast",
  methods: [
    // Card payment through a live Stripe Payment Link (single 5 CHF amount).
    { id: "card", urls: {
      breakfast: "https://buy.stripe.com/fZu3cvc3H7t670u9K91Fe01"
    } },
    // To configure later.
    { id: "twint", urls: {} },
    { id: "paypal", urls: {} }
  ]
};

export function supportUrl(methodId, amountId) {
  return SUPPORT.methods.find((method) => method.id === methodId)?.urls[amountId] || "";
}

export function methodAvailable(method) {
  return Object.values(method.urls).some(Boolean);
}
