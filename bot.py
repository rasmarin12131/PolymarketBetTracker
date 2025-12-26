import requests
import schedule
import time
import json
from telegram import Bot
from telegram.error import TelegramError
import settings


class PolymarketTracker:
    def __init__(self):
        self.bot = Bot(token=settings.TELEGRAM_BOT_TOKEN)
        self.previous_odds = {}  # Store previous odds for comparison
        self.chat_id = settings.TELEGRAM_CHAT_ID

    def load_bet_urls(self):
        """Load bet URLs from the betsurl.txt file."""
        try:
            with open(settings.BETS_FILE, 'r', encoding='utf-8') as f:
                urls = [line.strip() for line in f if line.strip() and not line.startswith('#')]
            return urls
        except FileNotFoundError:
            print(f"Error: {settings.BETS_FILE} not found. Please create it with bet URLs.")
            return []

    def extract_slug(self, url):
        """Extract the event slug from a Polymarket URL."""
        # Handle URLs like https://polymarket.com/event/slug-name
        if '/event/' in url:
            slug = url.split('/event/')[-1].split('?')[0]
            return slug
        return None

    def fetch_event_data(self, slug):
        """Fetch event data from Polymarket API."""
        try:
            url = f"https://gamma-api.polymarket.com/events/slug/{slug}"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
            response = requests.get(url, headers=headers, timeout=10)
            if response.status_code == 200:
                return response.json()
            else:
                print(f"Error fetching {slug}: Status {response.status_code}")
                return None
        except requests.RequestException as e:
            print(f"Request error for {slug}: {e}")
            return None

    def parse_odds(self, event_data):
        """Parse odds from event data."""
        if not event_data or 'markets' not in event_data:
            return None

        markets_odds = []
        for market in event_data.get('markets', []):
            if not market.get('outcomePrices'):
                continue

            # Parse outcome prices
            outcome_prices = market['outcomePrices']
            if isinstance(outcome_prices, str):
                outcome_prices = json.loads(outcome_prices)

            # Parse outcomes names
            outcomes = market.get('outcomes', [])
            if isinstance(outcomes, str):
                outcomes = json.loads(outcomes)

            # Get market name
            market_name = market.get('groupItemTitle') or (outcomes[0] if outcomes else 'Unknown')

            # Convert prices to percentages
            prices_percent = [round(float(p) * 100, 2) for p in outcome_prices]

            markets_odds.append({
                'market_name': market_name,
                'question': market.get('question', ''),
                'outcomes': outcomes,
                'prices': prices_percent,
                'token_ids': market.get('clobTokenIds', [])
            })

        return {
            'title': event_data.get('title', 'Unknown Event'),
            'slug': event_data.get('slug', ''),
            'markets': markets_odds
        }

    def send_notification(self, message):
        """Send a notification via Telegram."""
        if not self.chat_id:
            print("Warning: TELEGRAM_CHAT_ID not set in settings.py")
            print(f"Message: {message}")
            return

        try:
            self.bot.send_message(
                chat_id=self.chat_id,
                text=message,
                parse_mode='HTML'
            )
            print(f"Notification sent: {message[:50]}...")
        except TelegramError as e:
            print(f"Failed to send Telegram message: {e}")

    def check_odds_changes(self):
        """Check all tracked bets for odds changes."""
        urls = self.load_bet_urls()
        if not urls:
            return

        print(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] Checking {len(urls)} bets...")

        for url in urls:
            slug = self.extract_slug(url)
            if not slug:
                print(f"Could not extract slug from: {url}")
                continue

            event_data = self.fetch_event_data(slug)
            if not event_data:
                continue

            current_odds = self.parse_odds(event_data)
            if not current_odds:
                continue

            # Check for changes
            if slug in self.previous_odds:
                self.compare_and_notify(slug, self.previous_odds[slug], current_odds)
            else:
                # First time tracking this event
                print(f"Started tracking: {current_odds['title']}")
                for market in current_odds['markets']:
                    odds_str = ' / '.join([f"{o}: {p}%" for o, p in zip(market['outcomes'], market['prices'])])
                    print(f"  - {market['market_name']}: {odds_str}")

            # Store current odds
            self.previous_odds[slug] = current_odds

    def compare_and_notify(self, slug, old_odds, new_odds):
        """Compare old and new odds, send notification if changed significantly."""
        for new_market in new_odds['markets']:
            # Find corresponding old market
            old_market = None
            for om in old_odds['markets']:
                if om['market_name'] == new_market['market_name']:
                    old_market = om
                    break

            if not old_market:
                continue

            # Check if any price changed significantly
            has_significant_change = False
            for old_price, new_price in zip(old_market['prices'], new_market['prices']):
                if abs(new_price - old_price) >= settings.MIN_ODDS_CHANGE:
                    has_significant_change = True
                    break

            if has_significant_change:
                # Format grouped odds: 70/30 → → → 71/29
                old_odds_str = '/'.join([f"{int(p)}" for p in old_market['prices']])
                new_odds_str = '/'.join([f"{int(p)}" for p in new_market['prices']])

                # Console output in grouped format
                print(f"{new_market['market_name']}:{old_odds_str} → → → {new_odds_str}")

                # Telegram notification with grouped format
                message = (
                    f"<b>Odds Change Alert!</b>\n\n"
                    f"<b>Event:</b> {new_odds['title']}\n"
                    f"<b>Market:</b> {new_market['market_name']}\n\n"
                    f"<b>{old_odds_str}</b> → → → <b>{new_odds_str}</b>\n\n"
                    f"<a href='https://polymarket.com/event/{slug}'>View on Polymarket</a>"
                )

                self.send_notification(message)

    def run(self):
        """Run the tracker with scheduled checks."""
        print("="*50)
        print("Polymarket Bet Tracker Started")
        print("="*50)

        if not self.chat_id:
            print("\nWARNING: TELEGRAM_CHAT_ID not set!")
            print("To get your chat ID:")
            print("1. Message your bot on Telegram")
            print("2. Visit: https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates")
            print("3. Find your chat ID in the response")
            print("4. Set it in settings.py\n")

        # Initial check
        self.check_odds_changes()

        # Schedule periodic checks
        schedule.every(settings.CHECK_INTERVAL_SECONDS).seconds.do(self.check_odds_changes)

        print(f"\nChecking every {settings.CHECK_INTERVAL_SECONDS} seconds...")
        print("Press Ctrl+C to stop\n")

        while True:
            schedule.run_pending()
            time.sleep(1)


def main():
    tracker = PolymarketTracker()
    try:
        tracker.run()
    except KeyboardInterrupt:
        print("\nTracker stopped.")


if __name__ == "__main__":
    main()
