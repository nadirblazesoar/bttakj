// The chorus. Bitcoin culture talks to itself in slogans, and the whole point
// of this plugin is that the slogans show up unprompted — especially the one
// that says do nothing. No QML imports, so the CLI can read the same bank.

var HODL = [
  "HODL.",
  "HODL. That is the whole strategy.",
  "You are not a trader. HODL.",
  "Hold on for dear life.",
  "The plan has always been: do nothing.",
  "Zoom out. Then HODL.",
  "Selling is how you lose bitcoin.",
  "Four years is the shortest useful timeframe.",
  "Time in the market beats timing the market.",
  "Your future self is asking you to HODL.",
  "Nobody ever regretted holding longer.",
  "1 BTC = 1 BTC. HODL.",
  "Do nothing. Do it well.",
  "The strongest hand in the room is the one not moving.",
  "Every cycle pays the bored.",
  "You already made this decision. Stop re-making it."
]

var WISDOM = [
  "Not your keys, not your coins.",
  "Not your keys, not your bitcoin.",
  "Don't trust. Verify.",
  "Bitcoin is not crypto.",
  "Bitcoin ≠ cash. Bitcoin ≠ blockchain.",
  "21 million. No more, ever.",
  "Be your own bank.",
  "Stack sats. Stay humble.",
  "Cold storage is not optional.",
  "Fix the money, fix the world.",
  "Tick tock, next block.",
  "Exchanges are where bitcoin goes missing.",
  "Withdraw to self-custody.",
  "Test your seed phrase backup. Today.",
  "A wallet you never restored is not a backup.",
  "Volatility is the price of admission.",
  "Price is what you pay. Scarcity is what you get.",
  "There is no second best.",
  "Bitcoin doesn't care about your feelings.",
  "Deflation is a feature.",
  "Run your own node.",
  "Verify the 21M yourself. That is the point.",
  "Number go up is a consequence, not a plan.",
  "The halving already happened. Math is patient.",
  "Have fun staying poor — or don't, and stack.",
  "Nobody gets rich in one cycle. They get rich across four.",
  "Your keys, your coins. Anyone else's keys, their coins.",
  "An exchange is a bus stop, not a home.",
  "Learn to think in sats. That is the real unit.",
  "A bank can freeze your account. Math cannot.",
  "Inflation is a tax nobody voted for.",
  "The only asset you can carry across a border in your head.",
  "Nobody needs permission. That is the whole invention.",
  "Every four years, the same lesson and the same forgetting.",
  "Ignore the ticker. Verify the supply.",
  "The whitepaper is nine pages. Read it once a year.",
  "If you cannot explain it to yourself, you own too much of it.",
  "Custody is a skill, not a purchase.",
  "Multisig is cheaper than regret.",
  "Write the seed on metal. Paper burns.",
  "One backup is no backup.",
  "Bear markets are for building. Bull markets are for bragging.",
  "Leverage is how bitcoiners become ex-bitcoiners.",
  "You do not beat the market. You outlast it.",
  "No CEO to call, no button to press. By design.",
  "The second best time to buy is a boring recurring order."
]

var MOON = [
  "TO THE MOON 🚀",
  "🚀 UP ONLY",
  "This is not the top. It never is.",
  "FOMO detected. Breathe.",
  "Everyone is a genius in a green candle.",
  "Green everywhere. Still don't sell.",
  "Somebody is selling this. Don't be somebody.",
  "Number go up technology, working as designed.",
  "Careful: this feels like the top. It rarely is.",
  "Do not check the price 40 more times today.",
  "Green candles are loud. Conviction is quiet.",
  "Everyone is a long-term investor until +40%.",
  "Parabolas end. Ownership does not have to."
]

var UP = [
  "Quietly green. Stay boring.",
  "Up and to the right. Keep stacking.",
  "Steady climb. Nothing to do here.",
  "Green day. Same plan as a red day.",
  "Stay humble, stack sats.",
  "Nice. Now put the phone down.",
  "Do not confuse a good week with a good decision."
]

var FLAT = [
  "Boring is bullish.",
  "Sideways is accumulation.",
  "Nothing happens, then everything happens.",
  "Crab market. Perfect time to do nothing.",
  "Flat price, same 21 million.",
  "No news is a feature.",
  "Chop is where impatient money leaves."
]

var DOWN = [
  "Red day. Discount detected.",
  "Weak hands are being handed to you.",
  "Zoom out. This bar disappears.",
  "Dip is a feature.",
  "FUD is temporary. Scarcity is not.",
  "Red is the fee for the ride.",
  "Cheap sats always look expensive in the moment."
]

var CRASH = [
  "FUD! FUD! FUD! Do not panic sell.",
  "Blood in the streets. That is where the sats are.",
  "Bitcoin has died 400+ times. Still here.",
  "This is fine. HODL.",
  "-30% is a Tuesday. Zoom out.",
  "Panic sellers gonna panic. You DCA.",
  "The chart is red. The supply cap is not.",
  "Nothing is broken. The price is on sale.",
  "Capitulation feels like clarity. It is not.",
  "The chart is testing you, not bitcoin."
]

var EXTREME_GREED = [
  "EXTREME GREED — check yourself.",
  "Everyone is greedy. Be careful.",
  "Peak euphoria is not an entry.",
  "When taxi drivers give you tips, take profits — or don't, and HODL.",
  "Euphoria is the most expensive emotion."
]

var GREED = [
  "Greed is in the air. Keep the plan.",
  "FOMO is a tax on the impatient."
]

var FEAR = [
  "Fear on the tape. Fear is where sats are cheap.",
  "Others are fearful. You know the quote."
]

var EXTREME_FEAR = [
  "EXTREME FEAR — historically, a gift.",
  "Maximum pain, maximum opportunity.",
  "Be greedy when others are fearful.",
  "The bottom feels exactly like this.",
  "The best entries always feel like mistakes."
]

var PROFIT = [
  "In profit. That is not a sell signal.",
  "Green P/L. Paper gains stay paper until you ruin them.",
  "Winning. Do nothing, expertly."
]

var LOSS = [
  "Underwater is normal. Ask any 2021 buyer from 2024.",
  "Red P/L is rent for the ride.",
  "Down on paper. Only realized if you sell."
]

var REGIME_BANKS = {
  moon: MOON, up: UP, flat: FLAT, down: DOWN, crash: CRASH
}

// A stable index instead of Math.random: the same tick shows the same line
// on every repaint, and the phrase only turns over when the caller advances
// the seed.
function pick(bank, seed) {
  if (!bank || bank.length === 0) return ""
  var n = Math.abs(Math.floor(Number(seed) || 0))
  return bank[n % bank.length]
}

// The hero line under the price. Sentiment extremes outrank the daily move —
// "extreme greed" is the more useful warning on a +2% day — and every third
// rotation falls back to plain HODL, which is the message that matters.
function heroLine(regime, fngValue, seed) {
  var n = Math.abs(Math.floor(Number(seed) || 0))
  var fng = Number(fngValue)
  if (n % 3 === 2) return pick(HODL, n / 3)
  if (isFinite(fng)) {
    if (fng >= 80 && n % 3 === 1) return pick(EXTREME_GREED, n)
    if (fng <= 20 && n % 3 === 1) return pick(EXTREME_FEAR, n)
  }
  return pick(REGIME_BANKS[regime] || FLAT, n)
}

function sentimentLine(fngValue) {
  var fng = Number(fngValue)
  if (!isFinite(fng)) return ""
  if (fng <= 24) return pick(EXTREME_FEAR, fng)
  if (fng <= 44) return pick(FEAR, fng)
  if (fng <= 55) return pick(FLAT, fng)
  if (fng <= 74) return pick(GREED, fng)
  return pick(EXTREME_GREED, fng)
}

function positionLine(plPct, seed) {
  var n = Number(plPct)
  if (!isFinite(n)) return pick(HODL, seed)
  return n >= 0 ? pick(PROFIT, seed) : pick(LOSS, seed)
}

// Notification headline for a move that crossed the alert threshold. Loud on
// purpose — this is the one that interrupts.
function alertHeadline(regime, changePct) {
  if (regime === "moon") return "🚀 TO THE MOON"
  if (regime === "crash") return "🩸 FUD! Bitcoin is dumping"
  return Number(changePct) >= 0 ? "Bitcoin is pumping" : "Bitcoin is dipping"
}

function alertBody(regime, seed) {
  if (regime === "moon") return pick(MOON, seed) + " Do not FOMO. " + pick(HODL, seed)
  if (regime === "crash") return pick(CRASH, seed) + " " + pick(HODL, seed + 1)
  return pick(REGIME_BANKS[regime] || FLAT, seed) + " " + pick(HODL, seed)
}

function reminder(seed) {
  var n = Math.abs(Math.floor(Number(seed) || 0))
  return n % 2 === 0 ? pick(HODL, n / 2) : pick(WISDOM, n)
}
