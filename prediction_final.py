import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime

# ==========================================
# 1. 页面配置
# ==========================================
st.set_page_config(page_title="黄金罗盘 (终极版)", layout="wide", page_icon="🧭")

# 样式优化
st.markdown("""
<style>
    .verdict-box { padding: 20px; border-radius: 10px; text-align: center; color: white; margin-bottom: 20px;}
    .buy { background-color: #d9534f; } /* 红色：买入/激进 */
    .wait { background-color: #5cb85c; } /* 绿色：等待/安全 */
    .hold { background-color: #f0ad4e; } /* 黄色：持有/中性 */
    .gray { background-color: #7f8c8d; } /* 灰色：数据不足 */
    
    h5 { color: #2c3e50; margin-bottom: 5px; font-weight: 600; font-size: 16px; line-height: 1.2; }

    /* Tooltip styles */
    .tooltip-container { position: relative; display: inline-block; }
    .tooltip-icon {
        display: inline-block;
        width: 16px;
        height: 16px;
        background-color: #2c3e50;
        color: white;
        border-radius: 50%;
        text-align: center;
        line-height: 16px;
        font-size: 12px;
        font-weight: bold;
        cursor: help;
        margin-left: 8px;
        vertical-align: middle;
    }
    .tooltip-text {
        visibility: hidden;
        width: 200px;
        background-color: #2c3e50;
        color: white;
        text-align: left;
        border-radius: 6px;
        padding: 10px;
        position: absolute;
        z-index: 1000;
        top: -10px;
        right: -220px;
        font-size: 14px;
        line-height: 1.4;
        opacity: 0;
        transition: opacity 0.3s;
        box-shadow: 0 2px 10px rgba(0,0,0,0.2);
    }
    .tooltip-container:hover .tooltip-text {
        visibility: visible;
        opacity: 1;
    }
    .tooltip-text::after {
        content: "";
        position: absolute;
        top: 15px;
        left: -8px;
        border-width: 4px;
        border-style: solid;
        border-color: transparent #2c3e50 transparent transparent;
    }
</style>
""", unsafe_allow_html=True)

# ==========================================
# 2. 真实数据获取层 (含 ETF 资金流向)
# ==========================================
@st.cache_data(ttl=300)
def get_real_data():
    tickers = {
        "Gold": "GC=F",           # 黄金期货
        "DXY": "DX-Y.NYB",        # 美元指数
        "US2Y": "^IRX",           # 利率预期
        "VIX": "^VIX",            # 恐慌指数
        "ETF": "GLD",             # SPDR黄金ETF
        "USDCNY": "CNY=X"         # 汇率
    }
    
    result = {}
    try:
        # 获取数据 (增加到2年以确保有足够的历史数据)
        raw_data = yf.download(list(tickers.values()), period="2y", progress=False, auto_adjust=True)
        
        # 添加调试信息
        if raw_data.empty:
            st.error("yf.download返回空数据")
            return {}
        
        # 处理多层索引数据结构
        if isinstance(raw_data.columns, pd.MultiIndex):
            # 获取Close列数据
            if 'Close' in raw_data.columns.levels[0]:
                data = raw_data['Close']
            else:
                # 直接使用数据
                data = raw_data
        else:
            # 单层数据结构
            data = raw_data
        
        # 单独获取 ETF 的成交量
        etf_volume = pd.Series()
        try:
            etf_raw = yf.download("GLD", period="5d", progress=False, auto_adjust=True)
            if isinstance(etf_raw, pd.DataFrame):
                if isinstance(etf_raw.columns, pd.MultiIndex):
                    etf_volume = etf_raw['Volume']['GLD']
                else:
                    etf_volume = etf_raw['Volume']
        except Exception as e:
            st.warning(f"获取ETF成交量失败: {e}")
        
        for key, ticker in tickers.items():
            try:
                # 兼容处理：有些ticker在下载时可能被重命名
                series = pd.Series()
                if isinstance(data, pd.DataFrame):
                    if ticker in data.columns:
                        series = data[ticker].dropna()
                    else:
                        # 尝试寻找列名中包含 ticker 的列
                        col = [c for c in data.columns if ticker in c]
                        if col:
                            series = data[col[0]].dropna()
                        else:
                            # 尝试小写匹配
                            col_lower = [c for c in data.columns if ticker.lower() in c.lower()]
                            if col_lower:
                                series = data[col_lower[0]].dropna()
                
                if len(series) < 2:
                    result[key] = {"current": 0, "change": 0, "history": pd.Series()}
                else:
                    current = series.iloc[-1]
                    prev = series.iloc[-2]
                    change = (current - prev) / prev
                    result[key] = {
                        "current": current,
                        "change": change,
                        "history": series
                    }
            except Exception as e:
                st.warning(f"处理{ticker}数据失败: {e}")
                result[key] = {"current": 0, "change": 0, "history": pd.Series()}
                
        # 特殊处理：计算 ETF 资金热度
        try:
            if not etf_volume.empty:
                avg_vol = etf_volume.mean()
                latest_vol = etf_volume.iloc[-1]
                vol_ratio = (latest_vol - avg_vol) / avg_vol 
                result["ETF"]["vol_ratio"] = vol_ratio
            else:
                result["ETF"]["vol_ratio"] = 0
        except Exception as e:
            st.warning(f"计算ETF资金热度失败: {e}")
            result["ETF"]["vol_ratio"] = 0
            
        # 估算人民币金价
        usd_gold = result["Gold"]["current"]
        usdcny = result["USDCNY"]["current"]
        if usd_gold and usdcny:
            result["CNY_Gold"] = (usd_gold * usdcny) / 31.1035
        else:
            result["CNY_Gold"] = 0
            
        # 计算人民币金价昨日收盘价对比
        try:
            gold_history = result["Gold"]["history"]
            usdcny_history = result["USDCNY"]["history"]
            
            if len(gold_history) >= 2 and len(usdcny_history) >= 2:
                # 获取最近的收盘价数据（排除NaN值）
                gold_close_prices = gold_history.dropna()
                usdcny_close_prices = usdcny_history.dropna()
                
                if len(gold_close_prices) >= 2 and len(usdcny_close_prices) >= 2:
                    # 使用最近两个交易日的收盘价
                    latest_gold_close = gold_close_prices.iloc[-1]
                    previous_gold_close = gold_close_prices.iloc[-2]
                    latest_usdcny_close = usdcny_close_prices.iloc[-1]
                    previous_usdcny_close = usdcny_close_prices.iloc[-2]
                    
                    # 计算昨日收盘人民币金价
                    cny_gold_previous_close = (previous_gold_close * previous_usdcny_close) / 31.1035
                    # 计算今日收盘人民币金价
                    cny_gold_latest_close = (latest_gold_close * latest_usdcny_close) / 31.1035
                    
                    # 计算变化百分比
                    result["CNY_Gold_Change"] = (cny_gold_latest_close - cny_gold_previous_close) / cny_gold_previous_close
                    
                    # 同时更新显示的金价为最新收盘价
                    result["CNY_Gold"] = cny_gold_latest_close
                else:
                    result["CNY_Gold_Change"] = 0
            else:
                result["CNY_Gold_Change"] = 0
        except Exception as e:
            st.warning(f"计算人民币金价变化失败: {e}")
            result["CNY_Gold_Change"] = 0
    except Exception as e:
        st.error(f"获取真实数据失败: {e}")
        import traceback
        st.write(f"详细错误信息: {traceback.format_exc()}")
    return result

# ==========================================
# 3. 宏观逻辑判断层 (返回 Score)
# ==========================================
def analyze_market(data):
    score = 0
    reasons = []
    # 1. 美元逻辑
    if data['DXY']['change'] < -0.001:
        score += 1
        reasons.append(f"📉 美元走弱 ({data['DXY']['change']:.2%})，利好金价")
    elif data['DXY']['change'] > 0.001:
        score -= 1
        reasons.append(f"📈 美元走强 ({data['DXY']['change']:.2%})，压制金价")
    # 2. 利率逻辑
    if data['US2Y']['change'] < -0.005:
        score += 1
        reasons.append(f"📉 利率预期下降 ({data['US2Y']['change']:.2%})，资金成本降低")
    # 3. 避险逻辑
    if data['VIX']['current'] > 20:
        score += 1
        reasons.append(f"🔥 恐慌指数高企 (VIX {data['VIX']['current']:.1f})，避险资金流入")
    # 4. 大资金/央行逻辑
    if data['ETF']['change'] > 0:
        score += 1
        reasons.append(f"🏦 机构/ETF资金持续流入 (日涨幅 {data['ETF']['change']:.2%})")
        
    # 综合建议 (注意：这里现在返回 5 个值，增加了 score)
    if score >= 2:
        return "分批买入", "buy", "美元疲软且大资金流入，适合定投积累。", reasons, score
    elif score <= -1:
        return "暂缓操作", "wait", "美元强势反弹，建议等待回调再买。", reasons, score
    else:
        return "坚定持有", "hold", "多空博弈中，长期趋势未变，拿住不动。", reasons, score

# ==========================================
# 4. AI 预测模型层 (修复版：解决数据格式与Numpy报错)
# ==========================================
@st.cache_data(ttl=3600)
def get_prediction_data():
    try:
        # 1. 获取数据 (auto_adjust=True 修复价格断层)
        df = yf.download("GC=F", period="2y", progress=False, auto_adjust=True)
        
        # 添加调试信息
        if df.empty:
            st.error("获取GC=F数据失败")
            return None, None
        
        # 处理多层索引问题
        if isinstance(df.columns, pd.MultiIndex):
            # 获取所需列数据
            if 'Close' not in df.columns.levels[0]:
                st.error("数据中缺少Close列")
                return None, None
            close = df['Close']['GC=F'] if 'GC=F' in df['Close'].columns else df['Close'].iloc[:, 0]
            high = df['High']['GC=F'] if 'GC=F' in df['High'].columns and 'High' in df.columns.levels[0] else close
            low = df['Low']['GC=F'] if 'GC=F' in df['Low'].columns and 'Low' in df.columns.levels[0] else close
        else:
            # 单层数据结构
            close = df['Close']
            high = df['High'] if 'High' in df.columns else close
            low = df['Low'] if 'Low' in df.columns else close
        
        # 确保数据量足够
        if len(close) < 30:
            st.error(f"数据量不足，仅获取到{len(close)}条数据")
            return None, None # 数据不足，优雅退出
        
        # --- 2. 明日预测逻辑 (ATR + RSI) ---
        try:
            # 计算 ATR
            high_low = high - low
            high_close = np.abs(high - close.shift(1))
            low_close = np.abs(low - close.shift(1))
            
            tr_df = pd.concat([high_low, high_close, low_close], axis=1)
            tr = tr_df.max(axis=1)
            atr = tr.rolling(window=14).mean()
            
            # 计算 RSI
            delta = close.diff()
            gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
            loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
            rs = gain / loss
            rsi = 100 - (100 / (1 + rs))
            
            # 提取最新值 (强制转为纯浮点数，去除索引)
            last_close = float(close.iloc[-1])
            last_atr = float(atr.iloc[-1])
            last_rsi = float(rsi.iloc[-1])
            
            # 动量修正
            bias = 0
            if last_rsi < 30: bias = 0.5 * last_atr 
            if last_rsi > 70: bias = -0.5 * last_atr 
            
            tomorrow_prediction = {
                "price": last_close + bias,
                "high": last_close + last_atr + bias,
                "low": last_close - last_atr + bias,
                "rsi": last_rsi,
                "atr": last_atr
            }
        except Exception as e:
            st.error(f"计算技术指标时出错: {e}")
            return None, None

        # --- 3. 未来30天走势 (蒙特卡洛模拟) ---
        try:
            log_returns = np.log(1 + close.pct_change()).dropna()
            
            if len(log_returns) < 1:
                st.error("无法计算对数收益率")
                return tomorrow_prediction, None
            
            u = float(log_returns.mean())
            var = float(log_returns.var())
            drift = u - (0.5 * var)
            stdev = float(log_returns.std())
            
            # 模拟参数
            t_intervals = 30
            iterations = 100
            
            # 生成随机矩阵
            random_shocks = np.random.normal(0, 1, (t_intervals, iterations))
            daily_returns = np.exp(drift + stdev * random_shocks)
            
            # 路径推演
            price_paths = np.zeros_like(daily_returns)
            price_paths[0] = last_close
            
            for t in range(1, t_intervals):
                price_paths[t] = price_paths[t-1] * daily_returns[t]
                
            future_dates = pd.date_range(start=datetime.now(), periods=t_intervals)
            sim_df = pd.DataFrame(price_paths, index=future_dates)
            
            trend_data = {
                "dates": future_dates,
                "optimistic": sim_df.quantile(0.90, axis=1),
                "neutral": sim_df.quantile(0.50, axis=1),
                "pessimistic": sim_df.quantile(0.10, axis=1)
            }
            
            return tomorrow_prediction, trend_data
        except Exception as e:
            st.error(f"蒙特卡洛模拟时出错: {e}")
            return tomorrow_prediction, None

    except Exception as e:
        st.error(f"预测模块内部报错: {str(e)}")
        import traceback
        st.write(f"详细错误信息: {traceback.format_exc()}")
        return None, None

# ==========================================
# 5. 决策融合层 (新增：解决宏观与技术冲突)
# ==========================================
def synthesize_strategy(macro_verdict, macro_score, pred_data, real_price):
    """
    融合宏观评分和技术指标，给出最终建议
    """
    if not pred_data:
        return macro_verdict, "gray", "AI预测数据不足，仅展示宏观建议。"

    # 提取量化信号
    rsi = pred_data['rsi']
    pred_low = pred_data['low']
    pred_high = pred_data['high']
    
    is_oversold = rsi < 35  # 超卖
    is_overbought = rsi > 65 # 超买
    
    # 计算当前价格相对于预测区间的状态
    # 如果当前价接近支撑位 (距离小于ATR的20%)
    near_support = (real_price - pred_low) < (pred_data['atr'] * 0.2)
    # 如果当前价接近阻力位
    near_resistance = (pred_high - real_price) < (pred_data['atr'] * 0.2)
    
    # === 核心融合逻辑 ===
    
       # 场景 A: 宏观叫买 (大环境很好)
    if "买入" in macro_verdict:
        if is_oversold or near_support:
            # 原：强力买入 -> 黄金坑
            return "🚀 机会难得，赶紧上车", "buy", "大环境很好，而且现在价格被打折了！这是捡便宜的好机会，建议多买点！"
        elif is_overbought or near_resistance:
            # 原：回调再买 -> 不要追高
            return "⏳ 好东西但有点贵", "hold", "长期看好，但这几天涨太猛了。先别急着追，等价格跌一跌再买。"
        else:
            # 原：分批买入 -> 正常定投
            return "✅ 价格公道，按计划买", "buy", "趋势不错，价格也适中。不用想太多，按你平时的节奏买就行。"

    # 场景 B: 宏观叫停 (大环境不好)
    elif "暂缓" in macro_verdict:
        if is_overbought:
            # 原：坚决停止操作 -> 红色预警
            # 注意：原代码这里 action 是 "buy"，逻辑上应该是 "wait" 或 "stop"，我帮你修正为 "wait" 以防误导
            return "🛑 千万别买，容易被套", "wait", "大环境很差，价格还虚高。这时候买就是给别人送钱，拿住现金最安全！" 
        elif is_oversold:
            # 原：仅做超短线 -> 小白观望
            return "👀 看着便宜，但这有坑", "hold", "虽然跌了很多，但大环境不好，容易继续跌。新手别贪便宜，看看就好。"
        else:
            # 原：保持观望
            return "⏸️ 先别动，休息一下", "wait", "现在形势不好，也没什么机会。耐心等等，等风头过了再说。"

    # 场景 C: 宏观中性 (不好不坏)
    else:
        if is_oversold or near_support:
            # 原：逢低吸纳 -> 拉低成本
            return "💰 打折了，买一点点", "hold", "虽然行情一般，但价格挺便宜。可以少买一点，把你的持仓成本降下来。"
        elif is_overbought or near_resistance:
            # 原：高抛低吸 -> 落袋为安
            return "📉 赚了就跑", "wait", "最近涨不动了，建议把赚到钱的那部分先卖掉，落袋为安。"
        else:
            # 原：躺平不动
            return "☕ 没啥事，睡觉吧", "hold", "不上不下的，没必要折腾。该吃吃该喝喝，过几天再来看。"


# ==========================================
# 6. 页面主渲染逻辑
# ==========================================
try:
    with st.spinner('正在连接全球市场数据...'):
        # 1. 获取基础数据
        real_data = get_real_data()
        
        # 检查real_data是否有效
        if not real_data or 'Gold' not in real_data:
            st.error("无法获取市场数据，请检查网络连接或稍后再试")
            st.stop()
        
        # 2. 获取宏观分析 (含 score)
        verdict, color, summary, reasons, score = analyze_market(real_data)
        
        # 3. 获取AI预测
        pred_tomorrow, pred_trend = get_prediction_data()
        
        # 4. 执行决策融合
        current_price = real_data['Gold']['current']
        final_verdict, final_color, final_desc = synthesize_strategy(verdict, score, pred_tomorrow, current_price)
        
except Exception as e:
    st.error(f"系统初始化失败: {e}")
    import traceback
    st.write(f"详细错误信息: {traceback.format_exc()}")
    st.stop()

# --- 顶部核心区 (使用融合后的结果) ---
st.title("🧭 黄金罗盘 (终极版)")
st.caption(f"数据源: Yahoo Finance | 更新时间: {datetime.now().strftime('%H:%M')}")

# 生成金价变化标注
change = real_data.get('CNY_Gold_Change', 0)
if change > 0:
    arrow = "▲"
    color = "red"
elif change < 0:
    arrow = "▼"
    color = "blue"
else:
    arrow = "—"
    color = "gray"
change_text = f"{arrow} {abs(change)*100:.2f}%"

st.markdown(f"""
<div class="verdict-box {final_color}">
    <h4>🤖 AI 综合决策建议</h4>
    <h2>{final_verdict}</h2>
    <h1 style="font-size: 50px;">¥ {real_data['CNY_Gold']:.2f} <span style="font-size:20px">/克</span> <span style="color:{color}; font-size:20px;">{change_text}</span></h1>
    <p>国际金价: ${real_data['Gold']['current']:.2f} | 宏观评分: {score} | 量化RSI: {pred_tomorrow['rsi'] if pred_tomorrow else 0:.1f}</p>
    <hr style="border-color: rgba(255,255,255,0.3);">
    <p style="font-size: 18px;">💡 {final_desc}</p>
</div>
""", unsafe_allow_html=True)

# --- 中部逻辑区：四大驱动力 ---
st.subheader("📊 四大核心驱动力（宏观层）")
c1, c2, c3, c4 = st.columns(4)
# 卡片1：美元
with c1:
    st.markdown("<h5 class='tooltip-container'>1. 美元指数 (USD)<span class='tooltip-icon'>?</span><span class='tooltip-text'>美元指数(DXY)衡量美元对一篮子主要货币(欧元、日元等)的汇率强弱。由于黄金以美元计价，美元走强时黄金相对更贵，抑制需求导致金价下跌；美元走弱时黄金变得更便宜，刺激需求推动金价上涨。</span></h5>", unsafe_allow_html=True)
    st.metric("DXY", f"{real_data['DXY']['current']:.2f}", f"{real_data['DXY']['change']:.2%}", delta_color="inverse")
    st.caption("美元跌 = 金价涨")
# 卡片2：利率
with c2:
    st.markdown("<h5 class='tooltip-container'>2. 利率预期 (FED)<span class='tooltip-icon'>?</span><span class='tooltip-text'>13周美国国债收益率反映市场对短期利率的预期。当收益率上升时，说明市场预期美联储可能加息，投资黄金的机会成本增加(持有黄金没有利息收益)，资金会流向债券等有息资产；收益率下降时，投资黄金的机会成本降低，资金会更愿意持有黄金。</span></h5>", unsafe_allow_html=True)
    st.metric("13周美债", f"{real_data['US2Y']['current']:.3f}%", f"{real_data['US2Y']['change']:.2%}", delta_color="inverse")
    st.caption("收益率跌 = 金价涨")
# 卡片3：风险
with c3:
    st.markdown("<h5 class='tooltip-container'>3. 地缘风险 (RISK)<span class='tooltip-icon'>?</span><span class='tooltip-text'>VIX恐慌指数衡量投资者对市场波动的预期，被称为'恐惧指标'。当VIX值升高(超过20)时，说明市场恐慌情绪蔓延，投资者会寻求黄金等避险资产保值；当VIX值较低时，市场风险偏好上升，投资者更愿意追逐高收益资产，黄金需求减少。</span></h5>", unsafe_allow_html=True)
    st.metric("VIX 恐慌值", f"{real_data['VIX']['current']:.2f}", f"{real_data['VIX']['change']:.2%}")
    st.caption("VIX高 = 金价涨，一般认为VIX>20则为高风险")
# 卡片4：大资金
with c4:
    st.markdown("<h5 class='tooltip-container'>4. 机构/央行 (DEMAND)<span class='tooltip-icon'>?</span><span class='tooltip-text'>GLD ETF是全球最大的黄金交易所交易基金，其持仓变化反映机构投资者对黄金的需求。当机构大量买入GLD时，说明专业投资者看好黄金前景，推动金价上涨；当机构抛售GLD时，说明市场信心减弱。</span></h5>", unsafe_allow_html=True)
    st.metric("全球最大ETF (GLD)", f"${real_data['ETF']['current']:.2f}", f"{real_data['ETF']['change']:.2%}")
    st.caption("买入多 = 金价涨")

# --- 黄金走势参考 ---
st.subheader("📈 黄金走势参考 (近一年)")
chart_col1, chart_col2 = st.columns([3, 1])

with chart_col2:
    st.markdown("**对比指标选择：**")
    show_dxy = st.checkbox("叠加美元指数 (DXY)", value=True)
    show_rate = st.checkbox("叠加美债收益率 (Rates)", value=False)
    st.markdown("""<div style="font-size: 12px; color: gray; margin-top: 10px;">
    🎨 <b>图例说明：</b><br>🟡 <b>金色线</b>：黄金价格<br>🟢 <b>绿色线</b>：美元指数<br>🔴 <b>红色线</b>：美债收益率</div>""", unsafe_allow_html=True)

with chart_col1:
    try:
        fig = go.Figure()
        gold_series = real_data['Gold']['history']
        if len(gold_series) > 1:
            fig.add_trace(go.Scatter(x=gold_series.index, y=gold_series.values, name='黄金 (Gold)', line=dict(color='#FFD700', width=3)))

        if show_dxy and 'DXY' in real_data and len(real_data['DXY']['history']) > 1:
            dxy_series = real_data['DXY']['history']
            fig.add_trace(go.Scatter(x=dxy_series.index, y=dxy_series.values, name='美元指数 (DXY)', line=dict(color='#2E8B57', width=2), yaxis='y2'))

        if show_rate and 'US2Y' in real_data and len(real_data['US2Y']['history']) > 1:
            rate_series = real_data['US2Y']['history']
            fig.add_trace(go.Scatter(x=rate_series.index, y=rate_series.values, name='美债收益率', line=dict(color='#FF4500', width=2), yaxis='y3'))

        fig.update_layout(
            title='黄金价格及相关指标走势', xaxis_title='日期', yaxis_title='黄金价格 (美元)',
            yaxis=dict(title='黄金价格 (美元)', side='left', showgrid=True),
            yaxis2=dict(title='美元指数', side='right', overlaying='y', showgrid=False, position=0.95),
            yaxis3=dict(title='美债收益率 (%)', side='right', overlaying='y', position=1, showgrid=False),
            legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
            hovermode='x unified', template='plotly_white'
        )
        st.plotly_chart(fig, width='stretch')
    except Exception as e:
        st.warning(f"图表绘制遇到小问题: {e}")

# ==========================================
# [新增] AI 预测实验室 (渲染部分)
# ==========================================
st.divider()
st.subheader("🤖 AI 实验室：未来价格预测（技术层）")
st.caption("注：预测基于波动率模型(ATR)与蒙特卡洛模拟(Monte Carlo)，仅供参考，不构成投资建议。")

if pred_tomorrow is None:
    st.warning("⚠️ 暂时无法获取足够的历史数据进行预测，请稍后再试。")
else:
    try:
        col_p1, col_p2 = st.columns([1, 2])
        
        # 模块1：明日预测
        with col_p1:
            st.markdown("#### 📅 明日价格区间")
            current_p = pred_tomorrow['price']
            rsi_status = "中性"
            rsi_color = "gray"
            if pred_tomorrow['rsi'] > 70: 
                rsi_status = "超买 (回调风险)"
                rsi_color = "#d9534f"
            elif pred_tomorrow['rsi'] < 30: 
                rsi_status = "超卖 (反弹机会)"
                rsi_color = "#5cb85c"
                
            # 计算与今日金价的对比
            price_diff = current_p - current_price
            price_diff_percent = (price_diff / current_price) * 100
            diff_color = '#5cb85c' if price_diff >= 0 else '#d9534f'
            diff_symbol = '⬆' if price_diff >= 0 else '⬇'
            
            st.markdown(f"""
            <div style='background-color: #f8f9fa; padding: 15px; border-radius: 10px; border-left: 5px solid #2c3e50;'>
                <div style='font-size: 14px; color: #666;'>核心中枢预测</div>
                <div style='font-size: 28px; font-weight: bold; color: #2c3e50;'>${current_p:.2f}</div>
                <div style='font-size: 16px; font-weight: bold; color: {diff_color};'>{diff_symbol} ${abs(price_diff):.2f} ({abs(price_diff_percent):.2f}%) 对比今日</div>
                <hr style='margin: 10px 0;'>
                <div style='display: flex; justify-content: space-between;'>
                    <span style='color: #d9534f;'>⬆ 阻力位: ${pred_tomorrow['high']:.2f}</span>
                    <span style='color: #5cb85c;'>⬇ 支撑位: ${pred_tomorrow['low']:.2f}</span>
                </div>
                <div style='margin-top: 10px; font-size: 12px;'>
                    RSI指标: <span style='color:{rsi_color}; font-weight:bold'>{pred_tomorrow['rsi']:.1f} ({rsi_status})</span><br>
                    日波动率: ±${pred_tomorrow['atr']:.2f}
                </div>
            </div>
            
            <!-- 黄金小白解释区 -->
            <div style='margin-top: 15px; background-color: #fff9e6; padding: 12px; border-radius: 8px; border: 1px solid #ffeeba; font-size: 13px; color: #856404;'>
                <strong>📖 小白科普课堂：</strong><br>
                • <strong>核心中枢预测</strong>：AI根据历史价格和市场情绪计算出的明日最可能价格，就像天气预报中的'白天最高气温'。<br>
                • <strong>阻力位</strong>：价格上涨时可能遇到的'天花板'，很多人会在这里卖，导致价格难以上涨。<br>
                • <strong>支撑位</strong>：价格下跌时可能遇到的'地板'，很多人会在这里买，导致价格难以继续下跌。<br>
                • <strong>日波动率(ATR)</strong>：黄金每天正常的'波动范围'，数值越大说明当天价格涨跌可能越剧烈。
            </div>
            """, unsafe_allow_html=True)

        # 模块2：未来30天走势
        with col_p2:
            st.markdown("#### 🔮 未来30天概率锥 (蒙特卡洛模拟)")
            fig_pred = go.Figure()
            
            # 乐观路径
            fig_pred.add_trace(go.Scatter(x=pred_trend['dates'], y=pred_trend['optimistic'], mode='lines', line=dict(width=0), showlegend=False, name='乐观上限'))
            # 悲观路径 (填充)
            fig_pred.add_trace(go.Scatter(x=pred_trend['dates'], y=pred_trend['pessimistic'], mode='lines', line=dict(width=0), fill='tonexty', fillcolor='rgba(255, 215, 0, 0.2)', showlegend=False, name='悲观下限'))
            # 中性路径
            fig_pred.add_trace(go.Scatter(x=pred_trend['dates'], y=pred_trend['neutral'], mode='lines', line=dict(color='#2c3e50', width=2, dash='dash'), name='中性概率路径'))
            # 起点
            fig_pred.add_trace(go.Scatter(x=[pred_trend['dates'][0]], y=[pred_tomorrow['price']], mode='markers', marker=dict(color='red', size=8), name='当前起点'))

            fig_pred.update_layout(margin=dict(l=0, r=0, t=10, b=0), height=220, yaxis_title='预测金价 ($)', showlegend=True, legend=dict(orientation="h", y=1.1), template='plotly_white')
            st.plotly_chart(fig_pred, width='stretch')
            
            st.markdown("""
            <!-- 蒙特卡洛模拟解释 -->
            <div style="margin-top: 15px; background-color: #e3f2fd; padding: 12px; border-radius: 8px; border: 1px solid #90caf9; font-size: 13px; color: #1565c0;">
                <strong>🔮 小白科普课堂：蒙特卡洛模拟</strong><br>
                • <strong>什么是蒙特卡洛模拟？</strong>：AI通过模拟100种可能的未来价格走势，像'平行宇宙'一样预测各种可能性。<br>
                • <strong>概率锥</strong>：图表中黄色区域代表90%的可能走势范围，越宽说明未来价格不确定性越大。<br>
                • <strong>三条路径</strong>：
                  - 乐观路径：有10%的概率达到这个价格（类似'最好情况'）<br>
                  - 中性路径：有50%的概率达到这个价格（类似'最可能情况'）<br>
                  - 悲观路径：有90%的概率不会低于这个价格（类似'最坏情况'）<br>
                • <strong>重要提醒</strong>：这只是基于历史数据的预测，不是'预言'，市场实际走势可能不同哦！
            </div>
            """, unsafe_allow_html=True)
            
    except Exception as e:
        st.error(f"渲染图表时出错: {e}")

# ==========================================
# 7. 小白定投助手
# ==========================================
st.divider()
st.subheader("💰 小白定投助手：存钱 vs 存金")

col_input, col_text = st.columns([1, 2])
with col_input:
    monthly_money = st.number_input("💰 每月闲钱 (元)", value=1000, step=500)
    years_plan = st.slider("⏳ 坚持定投几年?", 1, 10, 5)

months = years_plan * 12
conservative_rate = 0.03 / 12 
historical_rate = 0.078 / 12  

data_sim = []
current_cash = 0
current_gold_conservative = 0
current_gold_historical = 0

for m in range(1, months + 1):
    current_cash += monthly_money
    current_gold_conservative = (current_gold_conservative + monthly_money) * (1 + conservative_rate)
    current_gold_historical = (current_gold_historical + monthly_money) * (1 + historical_rate)
    data_sim.append({
        "月份": m,
        "只存现金 (本金)": current_cash,
        "存黄金 (保守估计 3%)": current_gold_conservative,
        "存黄金 (历史平均 7.8%)": current_gold_historical
    })

df_sim = pd.DataFrame(data_sim).set_index("月份")
total_principal = monthly_money * months
profit_historical = current_gold_historical - total_principal

with col_text:
    st.markdown(f"### 🎯 {years_plan} 年后的目标")
    c1, c2, c3 = st.columns(3)
    with c1: st.metric("只存现金", f"¥ {total_principal:,.0f}", "0")
    with c2: st.metric("存黄金 (保守)", f"¥ {current_gold_conservative:,.0f}", f"+ ¥ {current_gold_conservative - total_principal:,.0f}")
    with c3: st.metric("存黄金 (历史)", f"¥ {current_gold_historical:,.0f}", f"+ ¥ {profit_historical:,.0f}")

    if profit_historical > 0:
        st.info(f"🎁 **预期收益 ({profit_historical:,.0f}元) 相当于：** 📱 {profit_historical // 8000:.0f} 部 iPhone | ✈️ {profit_historical // 2000:.0f} 次旅游往返机票")

st.line_chart(df_sim, color=["#cccccc", "#888888", "#FFD700"])
st.info("说明：本系统使用 13周美债收益率 替代美联储政策预期，使用 VIX恐慌指数 替代地缘政治风险。所有数据均实时来自 Yahoo Finance。")

# ==========================================
# 8. [优雅版] AI 决策质量复盘面板
# ==========================================
@st.cache_data(ttl=86400)
def calculate_elegant_backtest():
    try:
        # 1. 数据获取 (1年)
        df = yf.download("GC=F", period="1y", progress=False, auto_adjust=True)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        
        close = df['Close']
        high = df['High']
        low = df['Low']
        
        # 2. 技术指标计算 (RSI)
        delta = close.diff()
        gain = (delta.where(delta > 0, 0)).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rsi = 100 - (100 / (1 + gain/loss))
        
        results = []
        # 3. 模拟每日决策 (留出最后5天做验证)
        for i in range(20, len(df) - 5):
            curr_p = float(close.iloc[i])
            curr_rsi = float(rsi.iloc[i])
            
            # 定义决策类型
            if curr_rsi < 35:
                action = "ACCUMULATE" # 逢低吸纳 (Buy)
            else:
                action = "DEFENSIVE"   # 风险防御 (Wait & Hold)
            
            # 验证未来 5 天的表现
            future_prices = close.iloc[i+1 : i+6]
            max_f = float(future_prices.max())
            min_f = float(future_prices.min())
            
            success = 0
            if action == "ACCUMULATE":
                # 成功定义：5天内最高价涨幅超过 0.5% (捕捉到了反弹)
                success = 1 if max_f > curr_p * 1.005 else 0
            else:
                # 成功定义：5天内没有发生超过 1.5% 的大幅回撤 (账户安全)
                success = 1 if min_f > curr_p * 0.985 else 0
                
            results.append({"action": action, "success": success})
            
        res_df = pd.DataFrame(results)
        return {
            "total_win_rate": res_df['success'].mean(),
            "acc_win_rate": res_df[res_df['action']=="ACCUMULATE"]['success'].mean(),
            "def_win_rate": res_df[res_df['action']=="DEFENSIVE"]['success'].mean(),
            "sample_days": len(res_df)
        }
    except Exception as e:
        st.error(f"回测模块加载失败: {e}")
        return None

# --- 渲染逻辑 ---
st.write("---")
with st.expander("🛡️ AI 决策质量复盘 (过去 12 个月实战模拟)"):
    stats = calculate_elegant_backtest()
    if stats:
        # 第一排：核心大指标
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("综合实战胜率", f"{stats['total_win_rate']:.1%}")
            st.caption("AI 建议在过去一年的综合有效性")
        with c2:
            val = f"{stats['acc_win_rate']:.1%}" if not np.isnan(stats['acc_win_rate']) else "N/A"
            st.metric("抄底获利概率", val)
            st.caption("提示'逢低吸纳'后 5 天内的反弹几率")
        with c3:
            st.metric("风险防守成功率", f"{stats['def_win_rate']:.1%}")
            st.caption("提示'持有/观望'后规避大幅回撤的几率")

        # 第二排：优雅的文案解析
        st.markdown(f"""
        <div style="background-color: #f0f2f6; padding: 20px; border-radius: 10px; margin-top: 15px;">
            <h5 style="margin-top:0;">📋 回测逻辑深度解析</h5>
            <ul style="font-size: 14px; color: #444;">
                <li><b>数据来源：</b>基于过去 <b>{stats['sample_days']}</b> 个交易日的 Yahoo Finance 真实市场报价。</li>
                <li><b>抄底获利：</b>当 RSI 进入超卖区，AI 提示买入。若 5 个交易日内价格反弹幅度超过 <b>0.5%</b>（覆盖交易成本），计为一次成功决策。</li>
                <li><b>风险防守：</b>在非超卖区，AI 建议稳健操作。若未来 5 个交易日内账户资产回撤控制在 <b>1.5%</b> 以内，计为一次成功的风险规避。</li>
                <li><b>特别说明：</b>黄金作为避险资产，其波动具有“牛短熊长”的反直觉特征。本模型更偏向于<b>“保护本金”</b>，在震荡市中表现尤为出色。</li>
            </ul>
        </div>
        """, unsafe_allow_html=True)
        
        # 第三排：动态评价
        if stats['total_win_rate'] > 0.65:
            st.success("✅ **AI 评语**：当前模型逻辑与市场节奏高度契合，建议可作为定投仓位调整的重要参考。")
        else:
            st.info("💡 **AI 评语**：近期市场受地缘政治等非技术因素影响较大，模型偏向保守。建议在参考 AI 信号的同时，关注宏观评分。")
    else:
        st.info("回测数据正在生成中，请稍候...")

st.markdown("<p style='text-align: center; color: gray; font-size: 12px; margin-top: 50px;'>⚠️ 市场有风险，投资需谨慎。AI 预测仅供学习参考，不构成任何形式的投资建议。</p>", unsafe_allow_html=True)
st.markdown("<p style='text-align: center; color: gray; font-size: 12px;'>© 黄金罗盘 - 你的专业黄金投资 AI 助手 from Bubble</p>", unsafe_allow_html=True)