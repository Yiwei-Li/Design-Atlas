export type Provider = "OPENAI" | "ANTHROPIC";
type Price = readonly [input: number, output: number];

export const priceSources: Record<Provider, string> = {
  OPENAI: "https://developers.openai.com/api/docs/pricing",
  ANTHROPIC: "https://platform.claude.com/docs/en/about-claude/pricing",
};

export const priceDate = "Dec 30, 2026";

// Standard short-context public USD rates per million tokens.
// Exact IDs and documented aliases only. The live account list is independent.
const prices: Record<Provider, Record<string, Price>> = {
  OPENAI: {
    "gpt-6.3-astra": [8, 40],
    "gpt-6.2-astra": [8, 40],
    "gpt-6.2-sol": [2, 10],
    "gpt-6.1-terra": [1, 5],
    "gpt-6-luna": [0.1, 0.5],
    "gpt-5.5": [5, 30],
    "gpt-5.4": [2.5, 15],
    "gpt-5.4-mini": [0.75, 4.5],
    "gpt-5.4-nano": [0.2, 1.25],
    "gpt-5.2": [1.75, 14],
    "gpt-5-mini": [0.25, 2],
    "gpt-5-mini-2025-08-07": [0.25, 2],
    "gpt-4.1": [2, 8],
    "gpt-4.1-2025-04-14": [2, 8],
    "gpt-4.1-mini": [0.4, 1.6],
    "gpt-4.1-mini-2025-04-14": [0.4, 1.6],
    "gpt-4o": [2.5, 10],
    "gpt-4o-mini": [0.15, 0.6],
    "gpt-4o-mini-2024-07-18": [0.15, 0.6],
  },
  ANTHROPIC: {
    "claude-fable-5-2": [8, 40],
    "claude-fable-5-1": [10, 50],
    "claude-fable-5": [10, 50],
    "claude-mythos-5-2": [8, 40],
    "claude-mythos-5-1": [10, 50],
    "claude-mythos-5": [10, 50],
    "claude-opus-5-6": [4, 20],
    "claude-opus-5-5": [4, 20],
    "claude-opus-5": [5, 25],
    "claude-opus-4-8": [5, 25],
    "claude-opus-4-7": [5, 25],
    "claude-opus-4-6": [5, 25],
    "claude-opus-4-5": [5, 25],
    "claude-opus-4-5-20251101": [5, 25],
    "claude-opus-4-1": [15, 75],
    "claude-opus-4-1-20250805": [15, 75],
    "claude-opus-4-0": [15, 75],
    "claude-opus-4-20250514": [15, 75],
    "claude-sonnet-5-6": [2, 10],
    "claude-sonnet-5-5": [2, 10],
    "claude-sonnet-5": [2, 10],
    "claude-sonnet-4-6": [3, 15],
    "claude-sonnet-4-5": [3, 15],
    "claude-sonnet-4-5-20250929": [3, 15],
    "claude-sonnet-4-0": [3, 15],
    "claude-sonnet-4-20250514": [3, 15],
    "claude-haiku-5-5": [0.1, 0.5],
    "claude-haiku-4-5": [1, 5],
    "claude-haiku-4-5-20251001": [1, 5],
  },
};

export function modelPrice(provider: Provider, id: string) {
  const catalog = prices[provider];
  return Object.hasOwn(catalog, id) ? catalog[id] : undefined;
}

const rates = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 3,
});

const estimates = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 3,
  maximumFractionDigits: 6,
});

export const formatRate = (value: number) => rates.format(value);
export const sampleOutputTokens = [350, 900] as const;

export function formatSampleCost([input, output]: Price, inputTokens: number) {
  return sampleOutputTokens
    .map((outputTokens) =>
      estimates.format(
        (input * inputTokens + output * outputTokens) / 1_000_000,
      ),
    )
    .join("–");
}
