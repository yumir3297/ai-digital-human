import { BarChart } from 'echarts/charts';
import { AriaComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { init, use } from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';

use([AriaComponent, BarChart, CanvasRenderer, GridComponent, TooltipComponent]);

export function mountOperationsTrend(element, trend, feedback) {
  const chart = init(element);
  const series = feedback ? [
    { name: '好评', type: 'bar', data: trend.map(item => item.positive), barMaxWidth: 20 },
    { name: '差评', type: 'bar', data: trend.map(item => item.negative), barMaxWidth: 20 },
  ] : [{ name: '问答量', type: 'bar', data: trend.map(item => item.count), barMaxWidth: 34 }];
  chart.setOption({
    animation: false, color: ['#37705a', '#a56536'], aria: { enabled: true }, tooltip: { trigger: 'axis' },
    grid: { top: 18, bottom: 28, left: 38, right: 14 },
    xAxis: { type: 'category', data: trend.map(item => item.date.slice(-5)) },
    yAxis: { type: 'value', minInterval: 1, splitLine: { lineStyle: { color: '#e5ebe6' } } },
    series,
  });
  return chart;
}
