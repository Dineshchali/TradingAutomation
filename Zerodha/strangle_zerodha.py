from datetime import datetime
from time import sleep
from dateutil import parser
from dotenv import find_dotenv
from dotenv import load_dotenv
from kiteconnect import KiteConnect
import os
import pandas as pd
from pymongo import MongoClient
from slack_sdk import WebClient

dotenv_file: str = find_dotenv()
load_dotenv(dotenv_file)

# MongoDB connection
CONNECTION_STRING = os.getenv("CONNECTION_STRING")
mongo_client = MongoClient(CONNECTION_STRING)
strategies = mongo_client['TradingSystems']['strangle']

# Slack client
slack_token = os.getenv("slack_token")
slack_client = WebClient(token=slack_token)

# Zerodha KiteConnect client
kite = KiteConnect(api_key=os.getenv("ZERODHA_API_KEY"))
kite.set_access_token(os.getenv("ZERODHA_ACCESS_TOKEN"))


def notify(message):
    print(message)
    try:
        slack_client.chat_postMessage(channel="strangle", text=message)
    except Exception as e:
        print(f"Slack notification failed: {e}")


def get_nifty_ltp():
    data = kite.ltp(["NSE:NIFTY 50"])
    return data["NSE:NIFTY 50"]["last_price"]


def get_option_ltp(tradingsymbol):
    data = kite.ltp([f"NFO:{tradingsymbol}"])
    return data[f"NFO:{tradingsymbol}"]["last_price"]


def get_option_symbol(strike, option_type):
    """Fetch the nearest-expiry NFO option tradingsymbol for a given NIFTY strike."""
    instruments = kite.instruments("NFO")
    df = pd.DataFrame(instruments)
    filtered = df[
        (df['name'] == 'NIFTY') &
        (df['instrument_type'] == option_type) &
        (df['strike'] == float(strike))
    ].copy()
    filtered = filtered.sort_values('expiry')
    row = filtered.iloc[0]
    return row['tradingsymbol'], row['expiry']


def record_details_in_mongo(call_option_symbol, put_option_symbol, strangle_entry_price, strategy_state, entry_time, expiry):
    notify("Recording strategy details in MongoDB...")
    strategy = {
        'instrument_name': "Nifty Strangle",
        'quantity': 75,
        'strategy_state': strategy_state,
        'entry_date': str(datetime.now().date()),
        'exit_date': str(datetime.now().date()),
        'entry_time': entry_time,
        'exit_time': '',
        'stop_loss': -1000,
        'target': 2000,
        'call_option_symbol': call_option_symbol,
        'put_option_symbol': put_option_symbol,
        'expiry': str(expiry),
        'strangle_entry_price': strangle_entry_price,
        'strangle_exit_price': 0,
        'running_pnl': 0,
        'exit_reason': '',
        'pnl': '',
        'net_pnl': '',
        'max_pnl_reached': 0,
        'min_pnl_reached': 0
    }
    strategies.insert_one(strategy)


def create_strangle():
    nifty_ltp = get_nifty_ltp()
    notify(f"Nifty LTP: {nifty_ltp}")
    atm_strike = round(nifty_ltp / 50) * 50
    call_strike = atm_strike + 50
    put_strike = atm_strike - 50
    call_option_symbol, expiry = get_option_symbol(call_strike, "CE")
    put_option_symbol, _ = get_option_symbol(put_strike, "PE")
    sell_price_call = get_option_ltp(call_option_symbol)
    sell_price_put = get_option_ltp(put_option_symbol)
    strangle_entry_price = sell_price_call + sell_price_put
    notify(f"Strangle created: {call_option_symbol} @ {sell_price_call} | {put_option_symbol} @ {sell_price_put} | Entry: {strangle_entry_price}")
    record_details_in_mongo(
        call_option_symbol=call_option_symbol,
        put_option_symbol=put_option_symbol,
        strangle_entry_price=strangle_entry_price,
        strategy_state="active",
        entry_time=datetime.now().strftime('%H:%M'),
        expiry=expiry
    )


def exit_strangle(reason):
    notify("Exiting Strangle Strategy...")
    strategy = strategies.find_one({'strategy_state': 'active'})
    buy_price_call = get_option_ltp(strategy['call_option_symbol'])
    buy_price_put = get_option_ltp(strategy['put_option_symbol'])
    strangle_exit_price = buy_price_call + buy_price_put
    pnl = (strategy['strangle_entry_price'] - strangle_exit_price) * strategy['quantity']
    net_pnl = pnl - 0.002 * abs(pnl)
    strategies.update_one(
        {'_id': strategy['_id']},
        {'$set': {
            'strangle_exit_price': strangle_exit_price,
            'exit_time': datetime.now().strftime('%H:%M'),
            'strategy_state': "Exited",
            'exit_reason': reason,
            'pnl': round(pnl, 2),
            'net_pnl': round(net_pnl, 2)
        }}
    )
    notify(f"Exited: {reason} | PnL: {round(pnl,2)} | Net PnL: {round(net_pnl,2)}")


def get_pnl(strategy):
    current_call_price = get_option_ltp(strategy['call_option_symbol'])
    current_put_price = get_option_ltp(strategy['put_option_symbol'])
    current_strangle_price = current_call_price + current_put_price
    running_pnl = (strategy['strangle_entry_price'] - current_strangle_price) * strategy['quantity']
    strategies.update_one({'_id': strategy['_id']}, {'$set': {'running_pnl': round(running_pnl, 2)}})
    print(f"Running PnL: {round(running_pnl, 2)}")
    return round(running_pnl, 2)


while True:
    current_time = datetime.now().time()
    notify("While Loop started for Strangle bot")
    if current_time >= parser.parse("09:20:00").time():
        if strategies.count_documents({'strategy_state': 'active'}) > 0:
            notify("Active Strangle Strategy Found, Monitoring...")
            strategy = strategies.find_one({'strategy_state': 'active'})
            if strategy['strategy_state'] == "active" and strategy['running_pnl'] < strategy['stop_loss']:
                notify("Stop Loss Hit, Exiting Strangle...")
                exit_strangle("Stop Loss Hit")
                break
            elif strategy['strategy_state'] == "active" and strategy['running_pnl'] > strategy['target']:
                notify("Target Achieved, Exiting Strangle...")
                exit_strangle("Target Achieved")
                break
            elif strategy['strategy_state'] == "active" and current_time >= parser.parse("15:00:00").time():
                notify("Market Close Time Reached, Exiting Strangle...")
                exit_strangle("Market Close")
                break
            elif strategy['strategy_state'] == "active" and strategy['max_pnl_reached'] < get_pnl(strategy):
                notify("Updating Max PnL Reached and Adjusting Stop Loss...")
                max_pnl_reached = get_pnl(strategy)
                stop_loss = strategy['stop_loss'] + max_pnl_reached
                notify(f"New Stop Loss Set at {round(stop_loss, 2)}")
                strategies.update_one(
                    {'_id': strategy['_id']},
                    {'$set': {'max_pnl_reached': max_pnl_reached, 'stop_loss': round(stop_loss, 2)}}
                )
            elif strategy['min_pnl_reached'] > get_pnl(strategy):
                notify("Updating Min PnL Reached...")
                strategies.update_one({'_id': strategy['_id']}, {'$set': {'min_pnl_reached': get_pnl(strategy)}})
        else:
            notify("No Active Strangle Strategy Found, Creating New Strangle...")
            create_strangle()
    else:
        notify("Market Not Open Yet for Strangle Bot")

    sleep(10)
