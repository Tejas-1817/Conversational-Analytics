import React, { useState, useMemo, useRef, useEffect } from 'react';
import * as echarts from 'echarts/core';
import ReactECharts from 'echarts-for-react';
import {
  TrendingUp,
  Award,
  Table as TableIcon,
  AlertCircle,
  Layers,
  BarChart2,
  PieChart,
  CircleDot,
  Percent,
  FileSpreadsheet,
  Image as ImageIcon,
  Sparkles,
  SlidersHorizontal,
  MoreVertical,
  Save,
  Check,
  Download
} from 'lucide-react';
import { InstantFilterTable } from './InstantFilterTable';

export interface ComboLayoutSpec {
  schema_version: number;
  x_axis: string;
  y_axes: Array<{
    position: 'left' | 'right';
    series_type: 'bar' | 'column' | 'line' | 'area';
    columns: string[];
    unit?: string | null;
  }>;
  split_by?: string | null;
}

export interface ChartProps {
  data: any;
  chartType: string;
  title?: string;
  columns?: string[];
  columnTypes?: Record<string, string>; // e.g. { revenue: 'NUMERIC', month: 'TIME_SERIES' }
  onPointClick?: (point: { category: string; value: any; seriesName?: string }) => void;
  hideToolbar?: boolean;
  comboSpec?: ComboLayoutSpec | null;
  onSaveInsight?: () => void;
  isSaved?: boolean;
  onDownloadCSV?: () => void;
}

// Signature Vibrant SaaS Palette & Gradients
export const vibrantSaasTheme = {
  palette: [
    '#6366F1', // Indigo
    '#06B6D4', // Cyan
    '#8B5CF6', // Violet
    '#10B981', // Emerald
    '#F59E0B', // Amber
    '#F43F5E', // Rose
    '#3B82F6', // Blue
    '#EC4899', // Pink
    '#14B8A6', // Teal
  ],
  gradients: [
    ['#6366F1', '#4F46E5'],
    ['#06B6D4', '#0891B2'],
    ['#8B5CF6', '#7C3AED'],
    ['#10B981', '#059669'],
    ['#F59E0B', '#D97706'],
    ['#F43F5E', '#E11D48'],
    ['#3B82F6', '#2563EB'],
  ],
  semantic: {
    positive: '#10B981',
    negative: '#EF4444',
    neutral: '#64748B',
  },
};

export const vividSaasTheme = {
  categorical: vibrantSaasTheme.palette,
  sequential: ['#F3E8FF', '#C4B5FD', '#8B5CF6', '#6D28D9', '#4C1D95'],
  semantic: vibrantSaasTheme.semantic,
  background: '#FAFAFA',
  text: '#111827',
  grid: '#F0F0F0',
};

const COLORS = vibrantSaasTheme.palette;

export const ChartRenderer: React.FC<ChartProps> = ({
  data,
  chartType,
  title,
  columns: customColumns,
  columnTypes = {},
  onPointClick,
  hideToolbar = false,
  comboSpec,
  onSaveInsight,
  isSaved = false,
  onDownloadCSV,
}) => {
  const echartsRef = useRef<any>(null);
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isMenuOpen) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setIsMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isMenuOpen]);

  // Active chart type state with support for interactive switching
  const [activeType, setActiveType] = useState<string>(chartType);

  useEffect(() => {
    setActiveType(chartType);
  }, [chartType]);

  // Rule Combo Dual-Axis Chart Layout Spec
  const effectiveComboSpec: ComboLayoutSpec | null = useMemo(() => {
    if (comboSpec && comboSpec.schema_version === 1) return comboSpec;
    if (data?.combo_spec && data.combo_spec.schema_version === 1) return data.combo_spec;
    if (data?.chart_config?.combo_spec && data.chart_config.combo_spec.schema_version === 1) return data.chart_config.combo_spec;
    return null;
  }, [comboSpec, data]);

  // Normalize input data into columns & rows format
  let rows: any[] = [];
  let columns: string[] = [];

  if (Array.isArray(data)) {
    rows = data;
    if (rows.length > 0 && typeof rows[0] === 'object' && rows[0] !== null) {
      columns = customColumns && customColumns.length > 0 ? customColumns : Object.keys(rows[0]);
    }
  } else if (data && typeof data === 'object') {
    if (Array.isArray(data.rows)) {
      rows = data.rows;
      columns = data.columns || (rows.length > 0 && typeof rows[0] === 'object' ? Object.keys(rows[0]) : []);
    } else if (Array.isArray(data.data)) {
      rows = data.data;
      columns = rows.length > 0 && typeof rows[0] === 'object' ? Object.keys(rows[0]) : [];
    }
  }

  // Zero Rows State
  if (!rows || rows.length === 0 || columns.length === 0) {
    return (
      <div style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '2rem',
        borderRadius: '14px',
        backgroundColor: 'rgba(148, 163, 184, 0.04)',
        border: '1px dashed var(--border-color, rgba(148, 163, 184, 0.25))',
        minHeight: '160px',
        textAlign: 'center'
      }}>
        <AlertCircle size={32} style={{ color: 'var(--text-muted, #94a3b8)', marginBottom: '0.75rem' }} />
        <h4 style={{ margin: 0, fontSize: '1rem', fontWeight: 600, color: 'var(--text-main, #0F172A)' }}>
          No matching records found.
        </h4>
        <p style={{ margin: '0.25rem 0 0 0', fontSize: '0.85rem', color: 'var(--text-muted, #64748B)' }}>
          The query executed successfully but returned 0 data rows.
        </p>
      </div>
    );
  }

  const firstCol = columns[0];
  const secondCol = columns[1] || columns[0];

  // Helper for Currency / Number formatting
  const formatVal = (val: any) => {
    if (val === null || val === undefined) return '-';
    if (typeof val === 'number') {
      if (Math.abs(val) >= 1_000_000) {
        return (val / 1_000_000).toLocaleString(undefined, { maximumFractionDigits: 2 }) + 'M';
      }
      if (Math.abs(val) >= 1_000) {
        return val.toLocaleString();
      }
      return val.toString();
    }
    return String(val);
  };

  // Helper for Exporting CSV
  const handleExportCSV = () => {
    if (!rows || rows.length === 0) return;
    const header = columns.join(',');
    const body = rows.map(r => columns.map(c => `"${String(r[c] ?? '').replace(/"/g, '""')}"`).join(',')).join('\n');
    const csvContent = 'data:text/csv;charset=utf-8,' + encodeURIComponent(`${header}\n${body}`);
    const link = document.createElement('a');
    link.setAttribute('href', csvContent);
    const exportName = (title && !['multi-domain pattern analysis', 'query results', 'query result'].includes(title.toLowerCase().trim())) ? title : 'analytics_export';
    link.setAttribute('download', `${exportName.toLowerCase().replace(/\s+/g, '_')}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  // Helper for Exporting PNG Image
  const handleExportPNG = () => {
    if (echartsRef.current) {
      const eInstance = echartsRef.current.getEchartsInstance?.();
      if (eInstance) {
        const url = eInstance.getDataURL({
          type: 'png',
          pixelRatio: 2,
          backgroundColor: '#FFFFFF',
        });
        const link = document.createElement('a');
        link.href = url;
        const exportName = (title && !['multi-domain pattern analysis', 'query results', 'query result'].includes(title.toLowerCase().trim())) ? title : 'chart_export';
        link.download = `${exportName.toLowerCase().replace(/\s+/g, '_')}.png`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
      }
    }
  };

  // Rule 1: KPI Single Card (rows == 1 AND columns == 1)
  if (activeType === 'kpi_card' || (rows.length === 1 && columns.length === 1)) {
    const rawVal = rows[0][firstCol];
    const displayVal = formatVal(rawVal);
    const shortLabel = firstCol
      .replace(/_/g, ' ')
      .replace(/\b(count|total|number|num|sum)\b/gi, '')
      .trim()
      .replace(/\b\w/g, l => l.toUpperCase()) || 'Total';

    return (
      <div style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'flex-start',
        justifyContent: 'center',
        padding: '1.25rem 1.5rem',
        borderRadius: '16px',
        background: 'linear-gradient(135deg, rgba(99, 102, 241, 0.08) 0%, rgba(6, 182, 212, 0.04) 100%)',
        border: '1px solid rgba(99, 102, 241, 0.18)',
        boxShadow: '0 8px 24px -4px rgba(0, 0, 0, 0.06)',
        position: 'relative',
        overflow: 'hidden',
        width: '100%',
        height: '100%',
        fontFamily: 'var(--font-results, "Helvetica Neue", Helvetica, Arial, sans-serif)',
        boxSizing: 'border-box'
      }}>
        <div style={{
          position: 'absolute', top: '-30px', right: '-30px',
          width: '120px', height: '120px',
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(99, 102, 241, 0.2) 0%, transparent 70%)',
          pointerEvents: 'none'
        }} />

        <div style={{
          fontSize: '0.75rem',
          fontWeight: 700,
          color: 'var(--text-muted, #64748B)',
          textTransform: 'uppercase',
          letterSpacing: '0.08em',
          marginBottom: '0.5rem'
        }}>
          {shortLabel}
        </div>

        {/* Metric Value Display */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%', marginBottom: '0.75rem' }}>
          <div style={{
            fontSize: '3.25rem',
            fontWeight: 900,
            color: 'var(--text-main, #0F172A)',
            letterSpacing: '-0.04em',
            lineHeight: 1
          }}>
            {displayVal}
          </div>

          <div style={{
            width: '44px',
            height: '44px',
            borderRadius: '12px',
            background: 'rgba(99, 102, 241, 0.12)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: 'var(--primary, #6366F1)'
          }}>
            <Award size={24} />
          </div>
        </div>

        <div style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '0.35rem',
          fontSize: '0.75rem',
          fontWeight: 600,
          color: 'var(--text-muted, #64748B)',
          background: 'rgba(148, 163, 184, 0.1)',
          border: '1px solid var(--border-color, rgba(148, 163, 184, 0.2))',
          borderRadius: '99px',
          padding: '0.2rem 0.65rem',
        }}>
          Verified Query Result
        </div>
      </div>
    );
  }

  // Multi KPI Cards (rows == 1 AND multiple numeric columns)
  if (activeType === 'multi_kpi' || (rows.length === 1 && columns.every(col => typeof rows[0][col] === 'number'))) {
    const mainRecord = rows[0];
    const numericCols = columns.filter(col => {
      if (columnTypes[col]) return columnTypes[col] === 'NUMERIC' || columnTypes[col] === 'PERCENTAGE';
      return typeof mainRecord[col] === 'number' || !isNaN(Number(mainRecord[col]));
    });
    const primaryCols = numericCols.slice(0, 3);
    const secondaryCols = numericCols.slice(3);

    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', width: '100%', fontFamily: 'var(--font-results, "Helvetica Neue", Helvetica, Arial, sans-serif)' }}>
        <div style={{
          display: 'grid',
          gridTemplateColumns: `repeat(${Math.min(primaryCols.length, 3)}, 1fr)`,
          gap: '0.75rem',
          width: '100%'
        }}>
          {primaryCols.map((col, idx) => {
            const shortLabel = col.replace(/_/g, ' ').replace(/\b(count|total|number|num|sum)\b/gi, '').trim().replace(/\b\w/g, l => l.toUpperCase()) || col;
            const colColor = COLORS[idx % COLORS.length];
            return (
              <div key={col} style={{
                padding: '1rem 1.25rem',
                borderRadius: '14px',
                background: `linear-gradient(135deg, ${colColor}12 0%, rgba(255, 255, 255, 0.02) 100%)`,
                border: `1px solid ${colColor}35`,
                boxShadow: '0 4px 16px rgba(0,0,0,0.05)',
                position: 'relative',
                overflow: 'hidden'
              }}>
                <div style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--text-muted, #64748B)', textTransform: 'uppercase', letterSpacing: '0.08em', marginBottom: '0.35rem' }}>
                  {shortLabel}
                </div>
                <div style={{ fontSize: '2.4rem', fontWeight: 900, color: colColor, letterSpacing: '-0.03em', lineHeight: 1 }}>
                  {formatVal(mainRecord[col])}
                </div>
                <div style={{
                  position: 'absolute', bottom: 0, right: 0,
                  width: '60px', height: '60px', borderRadius: '50%',
                  background: `radial-gradient(circle, ${colColor}25 0%, transparent 70%)`,
                  transform: 'translate(20px, 20px)'
                }} />
              </div>
            );
          })}
        </div>
        {secondaryCols.length > 0 && (
          <div style={{
            display: 'flex', gap: '1.5rem', flexWrap: 'wrap',
            padding: '0.75rem 1rem',
            background: 'rgba(148, 163, 184, 0.06)',
            borderRadius: '10px',
            border: '1px solid var(--border-color, rgba(148, 163, 184, 0.18))'
          }}>
            {secondaryCols.map((col, idx) => (
              <div key={col} style={{ display: 'flex', flexDirection: 'column', gap: '0.1rem' }}>
                <span style={{ fontSize: '0.65rem', fontWeight: 700, color: 'var(--text-muted, #64748B)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
                  {col.replace(/_/g, ' ')}
                </span>
                <span style={{ fontSize: '1.1rem', fontWeight: 700, color: COLORS[(idx + 3) % COLORS.length] }}>
                  {formatVal(mainRecord[col])}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  // Detail Card (rows == 1 AND columns > 1)
  if (activeType === 'detail_card' || (rows.length === 1 && columns.length > 1 && activeType !== 'table')) {
    const mainRecord = rows[0];
    const primaryTitle = title || (mainRecord[firstCol] ? String(mainRecord[firstCol]) : 'Record Detail');

    return (
      <div style={{
        padding: '1.5rem',
        borderRadius: '16px',
        background: 'var(--bg-card, #FFFFFF)',
        border: '1px solid var(--border-color, rgba(148, 163, 184, 0.2))',
        fontFamily: 'var(--font-results, "Helvetica Neue", Helvetica, Arial, sans-serif)',
        boxShadow: '0 8px 24px -4px rgba(0, 0, 0, 0.08)'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '1.25rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem' }}>
            <div style={{
              width: '38px',
              height: '38px',
              borderRadius: '10px',
              background: 'rgba(99, 102, 241, 0.12)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              color: '#6366F1'
            }}>
              <Sparkles size={20} />
            </div>
            <div>
              <h3 style={{ margin: 0, fontSize: '1.1rem', fontWeight: 700, color: 'var(--text-main, #0F172A)' }}>
                {primaryTitle}
              </h3>
              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted, #64748B)' }}>Structured Record Profile</span>
            </div>
          </div>
          <button
            onClick={() => setActiveType('table')}
            className="btn-ghost"
            style={{ fontSize: '0.75rem', display: 'flex', alignItems: 'center', gap: '4px' }}
          >
            <TableIcon size={14} /> View Table
          </button>
        </div>

        <div style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))',
          gap: '1rem',
          marginTop: '0.5rem'
        }}>
          {columns.map((col, idx) => (
            <div key={col} style={{
              padding: '0.85rem 1rem',
              borderRadius: '10px',
              backgroundColor: 'rgba(148, 163, 184, 0.05)',
              border: '1px solid rgba(148, 163, 184, 0.12)'
            }}>
              <div style={{ fontSize: '0.72rem', color: 'var(--text-muted, #64748B)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                {col.replace(/_/g, ' ')}
              </div>
              <div style={{
                fontSize: idx === 0 ? '1.15rem' : '1.05rem',
                fontWeight: 700,
                color: idx === 0 ? '#6366F1' : 'var(--text-main, #0F172A)',
                marginTop: '0.25rem',
                fontFamily: typeof mainRecord[col] === 'number' ? 'monospace' : 'inherit'
              }}>
                {formatVal(mainRecord[col])}
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  // Interactive Table View with Instant Filters
  if (activeType === 'table') {
    return (
      <div style={{ width: '100%', height: '100%', minHeight: '260px', display: 'flex', flexDirection: 'column' }}>
        <InstantFilterTable
          data={rows}
          columns={columns}
          columnTypes={columnTypes}
          truncated={Boolean((data as any)?.truncated || rows.length >= 10000)}
          title={title}
        />
      </div>
    );
  }

  // ECharts axis key resolution
  const hasColumnTypes = Object.keys(columnTypes).length > 0;

  const isIdColumn = (col: string) => /(_id|id|_pk|_fk)$/i.test(col.trim());
  const isCodeOrSkuCol = (col: string) => /(_sku|sku|_code|code|_uuid|uuid|hash)$/i.test(col.trim());
  const isNameOrTitleCol = (col: string) =>
    /(name|title|product|item|customer|store|category|label|description|brand|city|country|month|date|day|year|time|period)/i.test(col.trim()) &&
    !isIdColumn(col) && !isCodeOrSkuCol(col);

  // Intelligently find the best human-readable category column:
  // 1. Explicit name/title/product column (e.g. product_name, name, title)
  // 2. Non-ID, non-SKU categorical column
  // 3. Fallback to first non-ID column
  const preferredNameCol = columns.find(col => isNameOrTitleCol(col));
  const categoricalCols = hasColumnTypes
    ? columns.filter(col => (columnTypes[col] === 'CATEGORICAL' || columnTypes[col] === 'TIME_SERIES') && !isIdColumn(col))
    : columns.filter(col => !isIdColumn(col) && rows.some(r => typeof r[col] === 'string' && isNaN(Number(r[col]))));

  let resolvedXAxisKey = firstCol;
  if (preferredNameCol) {
    resolvedXAxisKey = preferredNameCol;
  } else if (categoricalCols.length > 0) {
    const nonSkuCol = categoricalCols.find(col => !isCodeOrSkuCol(col));
    resolvedXAxisKey = nonSkuCol || categoricalCols[0];
  } else {
    resolvedXAxisKey = columns.find(col => !isIdColumn(col) && !isCodeOrSkuCol(col)) || columns.find(col => !isIdColumn(col)) || firstCol;
  }

  const xAxisKey = resolvedXAxisKey;

  const hasNumericRowValue = (col: string) =>
    rows.some(r => {
      const val = r[col];
      if (typeof val === 'number') return Number.isFinite(val);
      if (typeof val === 'string') {
        const cleaned = val.trim().replace(/%$/, '').trim();
        return cleaned !== '' && Number.isFinite(Number(cleaned));
      }
      return false;
    });

  const yAxisKeys = hasColumnTypes
    ? columns.filter(col => col !== xAxisKey && !isIdColumn(col) && !isCodeOrSkuCol(col) && (columnTypes[col] === 'NUMERIC' || columnTypes[col] === 'PERCENTAGE') && hasNumericRowValue(col))
    : columns.filter(col =>
      col !== xAxisKey &&
      !isIdColumn(col) &&
      !isCodeOrSkuCol(col) &&
      hasNumericRowValue(col)
    );

  if (yAxisKeys.length === 0) {
    return (
      <div style={{ width: '100%', height: '100%', minHeight: '260px', display: 'flex', flexDirection: 'column' }}>
        <InstantFilterTable
          data={rows}
          columns={columns}
          columnTypes={columnTypes}
          truncated={Boolean((data as any)?.truncated || rows.length >= 10000)}
          title={title}
        />
      </div>
    );
  }

  const activeYKeys = yAxisKeys;
  const formatTitle = (str: string) => str.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());

  // Theme and Tooltips
  const commonTheme = {
    color: COLORS,
    textStyle: { fontFamily: '"Helvetica Neue", Helvetica, Arial, sans-serif', color: '#334155' },
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(15, 23, 42, 0.92)',
      borderColor: 'rgba(255, 255, 255, 0.1)',
      borderWidth: 1,
      textStyle: { color: '#F8FAFC', fontSize: 12 },
      padding: [10, 14],
      extraCssText: 'box-shadow: 0 12px 32px rgba(0, 0, 0, 0.28); border-radius: 10px; backdrop-filter: blur(8px);',
      axisPointer: {
        type: 'line',
        lineStyle: { color: 'rgba(99, 102, 241, 0.4)', type: 'dashed', width: 1.5 }
      },
      formatter: (params: any) => {
        if (!Array.isArray(params)) {
          return `<div style="font-weight:600;margin-bottom:4px;">${params.name}</div>
                  <div style="display:flex;align-items:center;gap:6px;">
                    <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${params.color};"></span>
                    <span>${params.seriesName || formatTitle(xAxisKey)}:</span>
                    <b>${typeof params.value === 'number' ? params.value.toLocaleString() : params.value}</b>
                  </div>`;
        }
        let res = `<div style="font-weight:700;font-size:12px;color:#94A3B8;margin-bottom:6px;">${params[0]?.axisValueLabel || ''}</div>`;
        params.forEach((item: any) => {
          const valStr = typeof item.value === 'number' ? item.value.toLocaleString() : item.value;
          res += `<div style="display:flex;align-items:center;justify-content:space-between;gap:16px;margin-top:3px;">
                    <div style="display:flex;align-items:center;gap:6px;">
                      <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${item.color};"></span>
                      <span style="color:#E2E8F0;font-size:12px;">${formatTitle(item.seriesName)}:</span>
                    </div>
                    <b style="color:#38BDF8;font-size:12px;">${valStr}</b>
                  </div>`;
        });
        return res;
      }
    },
    legend: {
      show: activeYKeys.length > 1,
      textStyle: { color: '#64748B', fontSize: 11, fontWeight: 500 },
      top: 0,
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 14,
      formatter: (name: string) => formatTitle(name),
    },
    grid: {
      left: 12,
      right: 16,
      top: activeYKeys.length > 1 ? 40 : 20,
      bottom: rows.length > 8 ? 68 : (rows.length > 5 ? 52 : 24),
      containLabel: true
    },
  };

  const isXRotated = rows.length > 5;
  const commonXAxis = {
    type: 'category',
    data: rows.map(r => r[xAxisKey]),
    axisLine: { show: true, lineStyle: { color: 'rgba(148, 163, 184, 0.35)' } },
    axisTick: { show: true, alignWithLabel: true, lineStyle: { color: 'rgba(148, 163, 184, 0.35)' } },
    axisLabel: {
      color: '#64748B',
      fontSize: 11,
      interval: 0,
      hideOverlap: false,
      rotate: isXRotated ? 35 : 0,
      align: isXRotated ? 'right' : 'center',
      verticalAlign: isXRotated ? 'middle' : 'top',
      margin: isXRotated ? 16 : 10,
      width: isXRotated ? 95 : 80,
      overflow: 'truncate'
    }
  };

  const commonYAxis = {
    type: 'value',
    min: 0,
    axisLine: { show: false },
    axisTick: { show: false },
    splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.12)', type: 'dashed' } },
    axisLabel: {
      color: '#64748B',
      fontSize: 11,
      formatter: (val: number) => formatVal(val)
    }
  };

  // DataZoom slider for large datasets
  const dataZoomConfig = rows.length > 8 ? [
    { type: 'inside', start: 0, end: 100 },
    {
      type: 'slider',
      show: true,
      showDetail: false,
      showDataShadow: false,
      bottom: 4,
      height: 14,
      borderColor: 'transparent',
      backgroundColor: 'rgba(148, 163, 184, 0.08)',
      fillerColor: 'rgba(99, 102, 241, 0.16)',
      handleSize: '100%',
      handleStyle: { color: '#6366F1', borderColor: '#818CF8' }
    }
  ] : [];

  // 1. Bar Chart Option
  const barOption = {
    ...commonTheme,
    xAxis: commonXAxis,
    yAxis: commonYAxis,
    dataZoom: dataZoomConfig,
    series: activeYKeys.map((key, idx) => {
      const colColor = COLORS[idx % COLORS.length];
      const grad = vibrantSaasTheme.gradients[idx % vibrantSaasTheme.gradients.length];
      const isMultiSeries = activeYKeys.length > 1;

      return {
        name: formatTitle(key),
        type: 'bar',
        data: rows.map(r => r[key]),
        barMaxWidth: 34,
        itemStyle: {
          borderRadius: [6, 6, 0, 0],
          color: (params: any) => {
            // When multi-series (e.g. Sales vs Target), color by series.
            // When single-series, give EACH bar its own distinct gradient!
            const chosenGrad = isMultiSeries
              ? grad
              : vibrantSaasTheme.gradients[params.dataIndex % vibrantSaasTheme.gradients.length];
            return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: chosenGrad[0] },
              { offset: 1, color: chosenGrad[1] }
            ]);
          }
        },
        emphasis: {
          focus: 'series',
          itemStyle: {
            shadowBlur: 10,
            shadowColor: (params: any) => {
              const chosenColor = isMultiSeries
                ? colColor
                : COLORS[params.dataIndex % COLORS.length];
              return `${chosenColor}50`;
            }
          }
        },

        label: {
          show: rows.length <= 10,
          position: 'top',
          color: '#64748B',
          fontSize: 10,
          formatter: (params: any) => formatVal(params.value)
        }
      };
    }),
  };

  // 2. Line Chart Option
  const lineOption = {
    ...commonTheme,
    xAxis: { ...commonXAxis, boundaryGap: false },
    yAxis: commonYAxis,
    dataZoom: dataZoomConfig,
    series: activeYKeys.map((key, idx) => {
      const colColor = COLORS[idx % COLORS.length];
      return {
        name: formatTitle(key),
        type: 'line',
        smooth: 0.35,
        symbol: 'circle',
        symbolSize: 6,
        showSymbol: rows.length <= 15,
        data: rows.map(r => r[key]),
        lineStyle: {
          width: 3,
          color: colColor,
          shadowColor: `${colColor}40`,
          shadowBlur: 8,
          shadowOffsetY: 4
        },
        itemStyle: {
          color: colColor,
          borderColor: '#FFFFFF',
          borderWidth: 2
        },
        emphasis: {
          focus: 'series',
          scale: true,
          itemStyle: {
            shadowBlur: 12,
            shadowColor: colColor
          }
        }
      };
    }),
  };

  // 3. Area Chart Option (Smooth Gradient Area)
  const areaOption = {
    ...commonTheme,
    xAxis: { ...commonXAxis, boundaryGap: false },
    yAxis: commonYAxis,
    dataZoom: dataZoomConfig,
    series: activeYKeys.map((key, idx) => {
      const colColor = COLORS[idx % COLORS.length];
      return {
        name: formatTitle(key),
        type: 'line',
        smooth: 0.35,
        symbol: 'circle',
        symbolSize: 6,
        showSymbol: rows.length <= 15,
        data: rows.map(r => r[key]),
        lineStyle: {
          width: 2.5,
          color: colColor
        },
        itemStyle: {
          color: colColor,
          borderColor: '#FFFFFF',
          borderWidth: 2
        },
        areaStyle: {
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: `${colColor}55` }, // 35% opacity
            { offset: 1, color: `${colColor}02` }, // 1% opacity
          ]),
        },
        emphasis: {
          focus: 'series',
          scale: true
        }
      };
    }),
  };

  // 4. Donut / Pie Chart Option
  const pieOption = {
    ...commonTheme,
    tooltip: {
      ...commonTheme.tooltip,
      trigger: 'item',
      formatter: (params: any) => `
        <div style="font-weight:700;margin-bottom:4px;color:#94A3B8;">${params.seriesName || formatTitle(activeYKeys[0])}</div>
        <div style="display:flex;align-items:center;gap:6px;">
          <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${params.color};"></span>
          <span>${params.name}:</span>
          <b>${typeof params.value === 'number' ? params.value.toLocaleString() : params.value} (${params.percent}%)</b>
        </div>
      `
    },
    legend: {
      ...commonTheme.legend,
      bottom: 0,
      top: 'auto',
      type: 'scroll'
    },
    grid: undefined,
    series: [{
      name: formatTitle(activeYKeys[0]),
      type: 'pie',
      radius: ['52%', '78%'],
      padAngle: 3,
      itemStyle: {
        borderRadius: 6,
        borderColor: '#FFFFFF',
        borderWidth: 2
      },
      label: {
        color: '#64748B',
        fontSize: 11,
        formatter: '{b}: {d}%'
      },
      emphasis: {
        scale: true,
        scaleSize: 8,
        itemStyle: {
          shadowBlur: 14,
          shadowColor: 'rgba(0, 0, 0, 0.2)'
        }
      },
      data: rows.map((r, i) => ({
        name: String(r[xAxisKey] ?? `Item ${i + 1}`),
        value: r[activeYKeys[0]],
        itemStyle: { color: COLORS[i % COLORS.length] }
      })),
    }],
  };

  // 5. Scatter Chart Option (X vs Y Correlation)
  const numColumns = columns.filter(col => {
    if (columnTypes[col]) return columnTypes[col] === 'NUMERIC' || columnTypes[col] === 'PERCENTAGE';
    return rows.some(r => typeof r[col] === 'number' || (typeof r[col] === 'string' && !isNaN(Number(r[col])) && r[col] !== ''));
  });
  const scatterXKey = numColumns[0] || activeYKeys[0] || firstCol;
  const scatterYKey = numColumns[1] || activeYKeys[1] || numColumns[0] || secondCol;
  const scatterLabelKey = columns.find(c => c !== scatterXKey && c !== scatterYKey && !isIdColumn(c)) || firstCol;

  const scatterOption = {
    ...commonTheme,
    tooltip: {
      ...commonTheme.tooltip,
      trigger: 'item',
      formatter: (params: any) => {
        const d = params.data || [];
        const xVal = typeof d[0] === 'number' ? d[0].toLocaleString() : d[0];
        const yVal = typeof d[1] === 'number' ? d[1].toLocaleString() : d[1];
        const label = d[2] || '';
        return `
          ${label ? `<div style="font-weight:700;margin-bottom:4px;color:#F8FAFC;">${label}</div>` : ''}
          <div style="display:flex;justify-content:space-between;gap:12px;color:#94A3B8;"><span>${formatTitle(scatterXKey)}:</span><b style="color:#F8FAFC;">${xVal}</b></div>
          <div style="display:flex;justify-content:space-between;gap:12px;color:#94A3B8;"><span>${formatTitle(scatterYKey)}:</span><b style="color:#38BDF8;">${yVal}</b></div>
        `;
      }
    },
    xAxis: {
      type: 'value',
      name: formatTitle(scatterXKey),
      nameLocation: 'middle',
      nameGap: 24,
      nameTextStyle: { color: '#64748B', fontSize: 11 },
      axisLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.25)' } },
      splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.12)', type: 'dashed' } },
      axisLabel: { color: '#64748B', fontSize: 11, formatter: (v: number) => formatVal(v) }
    },
    yAxis: {
      type: 'value',
      name: formatTitle(scatterYKey),
      nameTextStyle: { color: '#64748B', fontSize: 11 },
      axisLine: { show: false },
      splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.12)', type: 'dashed' } },
      axisLabel: { color: '#64748B', fontSize: 11, formatter: (v: number) => formatVal(v) }
    },
    dataZoom: dataZoomConfig,
    series: [{
      name: `${formatTitle(scatterXKey)} vs ${formatTitle(scatterYKey)}`,
      type: 'scatter',
      symbolSize: 12,
      data: rows.map(r => [
        Number(r[scatterXKey]) || 0,
        Number(r[scatterYKey]) || 0,
        String(r[scatterLabelKey] ?? '')
      ]),
      itemStyle: {
        color: '#6366F1',
        borderColor: 'rgba(255, 255, 255, 0.8)',
        borderWidth: 1.5,
        shadowBlur: 10,
        shadowColor: 'rgba(99, 102, 241, 0.4)'
      },
      emphasis: {
        scale: 1.4,
        itemStyle: {
          color: '#EC4899',
          shadowBlur: 14,
          shadowColor: 'rgba(236, 72, 153, 0.6)'
        }
      }
    }]
  };

  // 6. Pareto 80/20 Chart Option (Descending Bars + Cumulative % Curve)
  const paretoMetric = activeYKeys[0];
  const sortedParetoRows = [...rows].sort((a, b) => (Number(b[paretoMetric]) || 0) - (Number(a[paretoMetric]) || 0));
  const totalMetricSum = sortedParetoRows.reduce((sum, r) => sum + (Number(r[paretoMetric]) || 0), 0) || 1;
  let runningParetoSum = 0;
  const cumulativePercentages = sortedParetoRows.map(r => {
    runningParetoSum += (Number(r[paretoMetric]) || 0);
    return Number(((runningParetoSum / totalMetricSum) * 100).toFixed(1));
  });

  const paretoOption = {
    ...commonTheme,
    xAxis: {
      ...commonXAxis,
      data: sortedParetoRows.map(r => r[xAxisKey]),
    },
    yAxis: [
      {
        ...commonYAxis,
        name: formatTitle(paretoMetric),
        nameTextStyle: { color: '#64748B', fontSize: 10 },
      },
      {
        type: 'value',
        name: 'Cumulative %',
        min: 0,
        max: 100,
        position: 'right',
        axisLine: { show: false },
        splitLine: { show: false },
        axisLabel: { color: '#EC4899', fontSize: 10, formatter: '{value}%' }
      }
    ],
    dataZoom: dataZoomConfig,
    legend: {
      show: true,
      data: [formatTitle(paretoMetric), 'Cumulative %'],
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 14,
      textStyle: { color: '#64748B', fontSize: 11, fontWeight: 500 }
    },
    series: [
      {
        name: formatTitle(paretoMetric),
        type: 'bar',
        yAxisIndex: 0,
        data: sortedParetoRows.map(r => r[paretoMetric]),
        barMaxWidth: 30,
        itemStyle: {
          borderRadius: [4, 4, 0, 0],
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            { offset: 0, color: '#6366F1' },
            { offset: 1, color: '#4F46E5' }
          ])
        }
      },
      {
        name: 'Cumulative %',
        type: 'line',
        yAxisIndex: 1,
        smooth: 0.2,
        symbol: 'circle',
        symbolSize: 6,
        data: cumulativePercentages,
        lineStyle: { width: 2.5, color: '#EC4899' },
        itemStyle: { color: '#EC4899', borderColor: '#FFFFFF', borderWidth: 1.5 },
        markLine: {
          symbol: 'none',
          data: [
            {
              yAxis: 80,
              name: '80% Threshold',
              lineStyle: { color: '#EF4444', type: 'dashed', width: 1.5 },
              label: { position: 'start', formatter: '80% Cutoff', color: '#EF4444', fontSize: 10 }
            }
          ]
        }
      }
    ]
  };
  // 7. Funnel Chart Option (Exact Dual-Layer Comparison Funnel)
  const funnelPalette = ['#36B0E8', '#FBA564', '#6B84E8', '#BADC58', '#787C95', '#EC4899', '#14B8A6'];

  // Sort rows descending so the pipeline flows naturally from top to bottom
  const sortedFunnelRows = [...rows].map((r, i) => ({
    name: String(r[xAxisKey] ?? `Stage ${i + 1}`),
    value: Math.max(0, Number(r[activeYKeys[0]]) || 0),
  })).sort((a, b) => b.value - a.value);

  const topValue = sortedFunnelRows[0]?.value || 1;
  const stageCount = sortedFunnelRows.length;

  // Outer baseline series: creates the solid outer stepped trapezoids
  const outerExpectedData = sortedFunnelRows.map((item, idx) => {
    const baselineStep = Math.round(100 - (idx * (75 / Math.max(stageCount - 1, 1))));
    return {
      name: item.name,
      value: baselineStep,
      realValue: item.value,
      itemStyle: {
        color: funnelPalette[idx % funnelPalette.length],
        borderColor: '#FFFFFF',
        borderWidth: 1.5,
      }
    };
  });

  // Inner actual series: creates the white contour lines and centered percentages
  const innerActualData = sortedFunnelRows.map((item, idx) => {
    const conversionPct = topValue > 0 ? Math.round((item.value / topValue) * 100) : 0;
    return {
      name: item.name,
      value: conversionPct,
      realValue: item.value,
      itemStyle: {
        color: funnelPalette[idx % funnelPalette.length],
        borderColor: '#FFFFFF',
        borderWidth: 2,
      }
    };
  });

  const funnelOption = {
    ...commonTheme,
    title: {
      text: title || 'Funnel',
      left: 'center',
      top: 5,
      textStyle: {
        fontSize: 16,
        fontWeight: 700,
        color: '#1E293B',
      }
    },
    toolbox: {
      show: true,
      top: 5,
      right: 15,
      feature: {
        dataView: { readOnly: true },
        restore: {},
        saveAsImage: {}
      },
      iconStyle: {
        borderColor: '#64748B'
      }
    },
    tooltip: {
      trigger: 'item',
      formatter: (params: any) => {
        const row = sortedFunnelRows.find(r => r.name === params.name);
        const valStr = row?.value ? row.value.toLocaleString() : params.value;
        const pct = topValue > 0 && row ? ((row.value / topValue) * 100).toFixed(1) : params.value;
        return `
          <div style="font-weight:700;font-size:13px;color:#F8FAFC;margin-bottom:4px;">${params.name}</div>
          <div style="font-size:12px;color:#94A3B8;">Volume: <b style="color:#38BDF8;">${valStr}</b></div>
          <div style="font-size:12px;color:#94A3B8;margin-top:2px;">Conversion: <b style="color:#10B981;">${pct}%</b></div>
        `;
      }
    },
    legend: {
      orient: 'horizontal',
      bottom: 10,
      left: 'center',
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      itemGap: 14,
      textStyle: {
        color: '#475569',
        fontSize: 11,
        fontWeight: 500,
      },
      data: sortedFunnelRows.map(r => r.name)
    },
    series: [
      // 1. Outer Funnel: Forms the outer shape and displays stage labels on the right
      {
        name: 'Expected',
        type: 'funnel',
        left: '10%',
        top: 45,
        bottom: 50,
        width: '68%',
        minSize: '5%',
        maxSize: '100%',
        sort: 'descending',
        gap: 2,
        label: {
          show: true,
          position: 'right',
          formatter: '{b}',
          color: '#475569',
          fontSize: 12,
          fontWeight: 500,
        },
        labelLine: {
          show: true,
          length: 18,
          lineStyle: {
            width: 1,
            color: '#CBD5E1',
            type: 'solid'
          }
        },
        data: outerExpectedData,
      },
      // 2. Inner Funnel: Fits inside with white contour border lines and white % labels in center
      {
        name: 'Actual',
        type: 'funnel',
        left: '10%',
        top: 45,
        bottom: 50,
        width: '68%',
        maxSize: '80%',
        minSize: '5%',
        sort: 'descending',
        gap: 2,
        label: {
          show: true,
          position: 'inside',
          formatter: (params: any) => `${params.value}%`,
          color: '#FFFFFF',
          fontSize: 13,
          fontWeight: 600,
        },
        data: innerActualData,
      }
    ]
  };



  // 8. Heatmap Option (2D Matrix Density)
  const catColumns = columns.filter(col => !numColumns.includes(col));
  const heatXKey = catColumns[0] || firstCol;
  const heatYKey = catColumns[1] || secondCol || firstCol;
  const xCategories = Array.from(new Set(rows.map(r => String(r[heatXKey] ?? ''))));
  const yCategories = Array.from(new Set(rows.map(r => String(r[heatYKey] ?? ''))));
  const heatValues = rows.map(r => Number(r[activeYKeys[0]]) || 0);
  const minHeat = Math.min(...heatValues, 0);
  const maxHeat = Math.max(...heatValues, 100) || 100;

  const heatmapOption = {
    ...commonTheme,
    xAxis: { type: 'category', data: xCategories, splitArea: { show: true } },
    yAxis: { type: 'category', data: yCategories, splitArea: { show: true } },
    visualMap: {
      min: minHeat,
      max: maxHeat,
      calculable: true,
      orient: 'horizontal',
      left: 'center',
      bottom: 2,
      inRange: { color: ['#EEF2FF', '#818CF8', '#4F46E5', '#312E81'] }
    },
    series: [{
      name: formatTitle(activeYKeys[0]),
      type: 'heatmap',
      data: rows.map(r => [
        xCategories.indexOf(String(r[heatXKey] ?? '')),
        yCategories.indexOf(String(r[heatYKey] ?? '')),
        Number(r[activeYKeys[0]]) || 0
      ]),
      label: { show: rows.length <= 40, color: '#FFFFFF', fontSize: 10 }
    }]
  };

  // 9. Treemap Option (Hierarchical Categories)
  const treemapOption = {
    ...commonTheme,
    series: [{
      name: formatTitle(activeYKeys[0]),
      type: 'treemap',
      roam: false,
      leafDepth: 1,
      breadcrumb: { show: true },
      itemStyle: { borderColor: '#FFFFFF', borderWidth: 2, gapWidth: 2 },
      levels: [
        { itemStyle: { color: '#6366F1', gapWidth: 3 } },
        { colorSaturation: [0.35, 0.7], itemStyle: { gapWidth: 1 } }
      ],
      data: rows.map((r, i) => ({
        name: String(r[xAxisKey] ?? `Item ${i + 1}`),
        value: Number(r[activeYKeys[0]]) || 0,
        itemStyle: { color: COLORS[i % COLORS.length] }
      }))
    }]
  };

  // 10. Gantt Chart Option (Task Duration Timelines)
  const taskNames = rows.map(r => String(r[xAxisKey] ?? ''));
  const startOffsets = rows.map(r => Number(r[numColumns[0]]) || 0);
  const durations = rows.map(r => Number(r[numColumns[1] || numColumns[0]]) || 1);

  const ganttOption = {
    ...commonTheme,
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (params: any) => `${params[1]?.name || ''}: Duration ${params[1]?.value || 0}`
    },
    xAxis: { type: 'value', name: 'Timeline' },
    yAxis: { type: 'category', data: taskNames, inverse: true },
    series: [
      {
        name: 'Start Offset',
        type: 'bar',
        stack: 'gantt',
        itemStyle: { borderColor: 'transparent', color: 'transparent' },
        data: startOffsets
      },
      {
        name: 'Duration',
        type: 'bar',
        stack: 'gantt',
        itemStyle: {
          borderRadius: 6,
          color: (p: any) => vibrantSaasTheme.gradients[p.dataIndex % vibrantSaasTheme.gradients.length][0]
        },
        data: durations
      }
    ]
  };

  // 11. Geographic / Regional Map Plot Option
  const geoLocCol = columns.find(c => /(country|state|city|region|location|territory|province|postal|zip)/i.test(c)) || firstCol;
  const geoMetricCol = numColumns[0] || activeYKeys[0] || secondCol;
  const maxGeoVal = Math.max(...rows.map(r => Number(r[geoMetricCol]) || 0), 1);

  const geoOption = {
    ...commonTheme,
    tooltip: {
      ...commonTheme.tooltip,
      trigger: 'item',
      formatter: (params: any) => {
        const d = params.data || [];
        return `
          <div style="font-weight:700;margin-bottom:4px;color:#F8FAFC;">📍 ${d[2] || 'Region'}</div>
          <div style="display:flex;justify-content:space-between;gap:12px;color:#94A3B8;">
            <span>${formatTitle(geoMetricCol)}:</span>
            <b style="color:#38BDF8;">${typeof d[1] === 'number' ? d[1].toLocaleString() : d[1]}</b>
          </div>
        `;
      }
    },
    xAxis: {
      type: 'category',
      name: 'Geographic Region / Location',
      nameLocation: 'middle',
      nameGap: 28,
      data: rows.map(r => String(r[geoLocCol] ?? '')),
      axisLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.25)' } },
      axisLabel: { color: '#64748B', fontSize: 11, rotate: rows.length > 6 ? 25 : 0 }
    },
    yAxis: {
      type: 'value',
      name: formatTitle(geoMetricCol),
      axisLine: { show: false },
      splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.12)', type: 'dashed' } },
      axisLabel: { color: '#64748B', fontSize: 11, formatter: (v: number) => formatVal(v) }
    },
    series: [{
      name: formatTitle(geoMetricCol),
      type: 'scatter',
      symbolSize: (data: any) => {
        const val = Number(data[1]) || 0;
        return Math.max(14, Math.min(48, (val / maxGeoVal) * 44));
      },
      data: rows.map((r, i) => [
        String(r[geoLocCol] ?? ''),
        Number(r[geoMetricCol]) || 0,
        String(r[geoLocCol] ?? `Location ${i + 1}`)
      ]),
      itemStyle: {
        color: (params: any) => COLORS[params.dataIndex % COLORS.length],
        borderColor: '#FFFFFF',
        borderWidth: 2,
        shadowBlur: 14,
        shadowColor: (params: any) => `${COLORS[params.dataIndex % COLORS.length]}55`
      }
    }]
  };

  // Rule Combo Dual-Axis Chart
  let comboOption: any = null;
  const isComboRequested = activeType === 'combo' || activeType === 'combo_chart';

  if (isComboRequested || effectiveComboSpec) {
    const spec = effectiveComboSpec || {
      schema_version: 1,
      x_axis: xAxisKey,
      y_axes: [
        {
          position: 'left' as const,
          series_type: 'bar' as const,
          columns: [activeYKeys[0] || secondCol],
          unit: null,
        },
        ...(activeYKeys.length > 1 ? [{
          position: 'right' as const,
          series_type: 'line' as const,
          columns: [activeYKeys[1]],
          unit: activeYKeys[1]?.toLowerCase().includes('pct') || activeYKeys[1]?.toLowerCase().includes('margin') || activeYKeys[1]?.toLowerCase().includes('rate') ? '%' : null,
        }] : [])
      ]
    };

    const xCol = spec.x_axis || xAxisKey;
    const xData = rows.map(r => String(r[xCol] ?? ''));

    const leftAxisDef = spec.y_axes.find(a => a.position === 'left') || spec.y_axes[0];
    const rightAxisDef = spec.y_axes.find(a => a.position === 'right') || (spec.y_axes.length > 1 ? spec.y_axes[1] : null);

    const series: any[] = [];
    let colorIdx = 0;

    spec.y_axes.forEach((yAxisDef) => {
      const isRight = yAxisDef.position === 'right';
      const yAxisIndex = isRight ? 1 : 0;
      const typeStr = yAxisDef.series_type === 'column' ? 'bar' : yAxisDef.series_type;
      const isArea = typeStr === 'area';
      const eType = isArea ? 'line' : typeStr;

      (yAxisDef.columns || []).forEach((c) => {
        const seriesName = formatTitle(c);
        const sColor = COLORS[colorIdx % COLORS.length];
        colorIdx++;

        series.push({
          name: seriesName,
          type: eType,
          yAxisIndex,
          data: rows.map(r => {
            const val = r[c];
            return val === null || val === undefined || isNaN(Number(val)) ? null : Number(val);
          }),
          itemStyle: { color: sColor },
          ...(isArea ? {
            areaStyle: {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: sColor },
                { offset: 1, color: 'transparent' }
              ]),
              opacity: 0.3
            },
            smooth: true
          } : {}),
          ...(eType === 'line' ? {
            smooth: true,
            symbolSize: 6,
            lineStyle: { width: 3 }
          } : {}),
          ...(eType === 'bar' ? {
            borderRadius: [4, 4, 0, 0],
            barMaxWidth: 36
          } : {})
        });
      });
    });

    comboOption = {
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'cross', crossStyle: { color: '#999' } },
        backgroundColor: 'rgba(255, 255, 255, 0.96)',
        borderColor: '#E2E8F0',
        borderWidth: 1,
        textStyle: { color: '#1E293B', fontSize: 12 },
        formatter: (params: any[]) => {
          if (!params || !params.length) return '';
          let tip = `<div style="font-weight:600;margin-bottom:4px;border-bottom:1px solid #E2E8F0;padding-bottom:3px">${params[0].axisValueLabel}</div>`;
          params.forEach((p) => {
            const yDef = spec.y_axes.find(a => (a.columns || []).some(col => formatTitle(col) === p.seriesName));
            const unit = yDef?.unit || '';
            const valStr = p.value !== null && p.value !== undefined ? (typeof p.value === 'number' ? p.value.toLocaleString() : p.value) : '-';
            tip += `<div style="display:flex;align-items:center;gap:6px;margin-top:3px">
              <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${p.color}"></span>
              <span style="color:#64748B">${p.seriesName}:</span>
              <strong>${valStr}${unit ? ` ${unit}` : ''}</strong>
            </div>`;
          });
          return tip;
        }
      },
      legend: {
        show: true,
        top: 0,
        icon: 'circle',
        itemWidth: 8,
        itemHeight: 8,
        itemGap: 14,
        textStyle: { color: '#64748B', fontSize: 11, fontWeight: 500 },
      },
      grid: {
        left: 12,
        right: rightAxisDef ? 48 : 16,
        top: 35,
        bottom: rows.length > 8 ? 68 : (xData.length > 5 ? 52 : 24),
        containLabel: true
      },
      xAxis: {
        type: 'category',
        data: xData,
        axisLine: { show: true, lineStyle: { color: 'rgba(148, 163, 184, 0.35)' } },
        axisTick: { show: true, alignWithLabel: true, lineStyle: { color: 'rgba(148, 163, 184, 0.35)' } },
        axisLabel: {
          color: '#64748B',
          fontSize: 11,
          interval: 0,
          hideOverlap: false,
          rotate: xData.length > 5 ? 35 : 0,
          align: xData.length > 5 ? 'right' : 'center',
          verticalAlign: xData.length > 5 ? 'middle' : 'top',
          margin: xData.length > 5 ? 16 : 10,
          width: xData.length > 5 ? 95 : 80,
          overflow: 'truncate'
        }
      },
      yAxis: [
        {
          type: 'value',
          position: 'left',
          axisLine: { show: true, lineStyle: { color: 'rgba(148, 163, 184, 0.25)' } },
          axisLabel: {
            color: '#64748B',
            fontSize: 11,
            formatter: (v: number) => {
              const u = leftAxisDef?.unit || '';
              return `${formatVal(v)}${u}`;
            }
          },
          splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.12)', type: 'dashed' } }
        },
        ...(rightAxisDef ? [{
          type: 'value',
          position: 'right',
          axisLine: { show: true, lineStyle: { color: 'rgba(148, 163, 184, 0.25)' } },
          axisLabel: {
            color: '#64748B',
            fontSize: 11,
            formatter: (v: number) => {
              const u = rightAxisDef?.unit || '';
              return `${formatVal(v)}${u}`;
            }
          },
          splitLine: { show: false }
        }] : [])
      ],
      series
    };
  }

  // Resolve active chart option
  let selectedOption: any = barOption;
  if (activeType === 'line_chart') selectedOption = lineOption;
  else if (activeType === 'area_chart') selectedOption = areaOption;
  else if (activeType === 'pie_chart') selectedOption = pieOption;
  else if (activeType === 'scatter_chart' || activeType === 'scatter') selectedOption = scatterOption;
  else if (activeType === 'pareto_chart' || activeType === 'pareto') selectedOption = paretoOption;
  else if (activeType === 'funnel_chart' || activeType === 'funnel') selectedOption = funnelOption;
  else if (activeType === 'heatmap') selectedOption = heatmapOption;
  else if (activeType === 'treemap') selectedOption = treemapOption;
  else if (activeType === 'gantt_chart' || activeType === 'gantt') selectedOption = ganttOption;
  else if (activeType === 'geo_map' || activeType === 'geo_chart' || activeType === 'map') selectedOption = geoOption;
  else if (activeType === 'combo' || activeType === 'combo_chart') selectedOption = comboOption || barOption;

  // Determine Pattern A Dynamic Title
  const isGenericTitle = (t?: string) => {
    if (!t) return true;
    const clean = t.trim().toLowerCase();
    return (
      clean === 'multi-domain pattern analysis' ||
      clean === 'query results' ||
      clean === 'query result' ||
      clean === 'metric overview' ||
      clean === 'data overview' ||
      clean === 'table' ||
      clean === 'chart'
    );
  };

  const getComputedChartTitle = () => {
    if (title && !isGenericTitle(title)) return title;
    const validYKeys = (activeYKeys || []).filter(Boolean);
    if (validYKeys.length === 0) return 'Data Overview';

    const formatDim = (col: string) => {
      const stripped = col.replace(/_(name|id|code|pk|fk|uuid)$/i, '');
      const base = stripped.length >= 2 ? stripped : col;
      return base.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase()).trim();
    };

    const formatMetric = (col: string) => {
      return col.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase()).trim();
    };

    const metricsStr =
      validYKeys.length === 1
        ? formatMetric(validYKeys[0])
        : `${formatMetric(validYKeys[0])} & ${formatMetric(validYKeys[1])}`;

    if (xAxisKey && !validYKeys.includes(xAxisKey)) {
      const isTime = /(?:^|_)(date|time|timestamp|month|year|day|quarter|week)(?:_|$)/i.test(xAxisKey);
      const dimStr = formatDim(xAxisKey);
      return `${metricsStr} ${isTime ? 'over' : 'by'} ${dimStr}`;
    }

    return metricsStr || 'Data Overview';
  };

  const chartDisplayTitle = getComputedChartTitle();

  return (
    <div style={{
      width: '100%',
      height: '100%',
      minHeight: '260px',
      position: 'relative',
      display: 'flex',
      flexDirection: 'column',
      backgroundColor: 'var(--bg-card, #FFFFFF)',
      borderRadius: '14px',
      border: 'none',
      padding: '0.85rem 1rem 0.5rem 1rem',
      fontFamily: 'var(--font-results, "Helvetica Neue", Helvetica, Arial, sans-serif)',
      boxShadow: '0 4px 16px rgba(16, 24, 40, 0.08), 0 1px 3px rgba(16, 24, 40, 0.04)',
      boxSizing: 'border-box'
    }}>
      {/* Top Interactive Toolbar */}
      {!hideToolbar && (
        <div style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: '0.5rem',
          flexShrink: 0
        }}>
          <div style={{ fontSize: '0.85rem', fontWeight: 600, color: 'var(--text-main, #0F172A)' }}>
            {chartDisplayTitle}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
            {/* Chart Type Selector Pills */}
            <div style={{
              display: 'flex',
              background: 'rgba(148, 163, 184, 0.1)',
              padding: '2px',
              borderRadius: '8px',
              gap: '2px'
            }}>
              <button
                className="btn-ghost"
                onClick={() => setActiveType('bar_chart')}
                title="Bar Chart"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'bar_chart' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'bar_chart' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'bar_chart' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <BarChart2 size={13} />
              </button>
              <button
                className="btn-ghost"
                onClick={() => setActiveType('line_chart')}
                title="Line Chart"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'line_chart' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'line_chart' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'line_chart' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <TrendingUp size={13} />
              </button>
              <button
                className="btn-ghost"
                onClick={() => setActiveType('area_chart')}
                title="Area Chart"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'area_chart' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'area_chart' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'area_chart' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <Layers size={13} />
              </button>
              <button
                className="btn-ghost"
                onClick={() => setActiveType('pie_chart')}
                title="Donut Chart"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'pie_chart' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'pie_chart' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'pie_chart' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <PieChart size={13} />
              </button>
              {/* Scatter Button */}
              <button
                className="btn-ghost"
                onClick={() => setActiveType('scatter_chart')}
                title="Scatter Plot"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'scatter_chart' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'scatter_chart' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'scatter_chart' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <CircleDot size={13} />
              </button>

              {/* Pareto Button */}
              <button
                className="btn-ghost"
                onClick={() => setActiveType('pareto_chart')}
                title="Pareto 80/20 Chart"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'pareto_chart' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'pareto_chart' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'pareto_chart' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <Percent size={13} />
              </button>

              {/* Combo Dual-Axis Button */}
              <button
                className="btn-ghost"
                onClick={() => setActiveType('combo')}
                title="Combo Dual-Axis Chart"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'combo' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'combo' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'combo' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <SlidersHorizontal size={13} />
              </button>

              <button
                className="btn-ghost"
                onClick={() => setActiveType('table')}
                title="Data Table"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  background: activeType === 'table' ? 'var(--bg-card, #FFFFFF)' : 'transparent',
                  color: activeType === 'table' ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  boxShadow: activeType === 'table' ? '0 1px 4px rgba(0,0,0,0.08)' : 'none'
                }}
              >
                <TableIcon size={13} />
              </button>
            </div>

            {/* Dropdown Options (3 Vertical Dots) */}
            <div ref={menuRef} style={{ position: 'relative' }}>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setIsMenuOpen((prev) => !prev);
                }}
                title="More options"
                style={{
                  padding: '4px 6px',
                  borderRadius: '6px',
                  color: isMenuOpen ? 'var(--primary, #6366F1)' : 'var(--text-muted)',
                  background: 'transparent',
                  backgroundColor: 'transparent',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  cursor: 'pointer',
                  border: 'none',
                  outline: 'none',
                  boxShadow: 'none',
                  transition: 'color 0.15s ease',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.backgroundColor = 'transparent';
                  e.currentTarget.style.color = 'var(--primary, #6366F1)';
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.backgroundColor = 'transparent';
                  e.currentTarget.style.color = isMenuOpen ? 'var(--primary, #6366F1)' : 'var(--text-muted)';
                }}
              >
                <MoreVertical size={14} />
              </button>

              {isMenuOpen && (
                <div
                  style={{
                    position: 'absolute',
                    top: '100%',
                    right: 0,
                    marginTop: '4px',
                    backgroundColor: 'var(--bg-card, #FFFFFF)',
                    border: '1px solid var(--border-color, #E2E8F0)',
                    borderRadius: '8px',
                    boxShadow: '0 4px 16px rgba(0, 0, 0, 0.12)',
                    zIndex: 50,
                    minWidth: '220px',
                    padding: '6px 0',
                    display: 'flex',
                    flexDirection: 'column',
                  }}
                  onClick={(e) => e.stopPropagation()}
                >
                  {onSaveInsight && (
                    <button
                      type="button"
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'flex-start',
                        gap: '10px',
                        width: '100%',
                        padding: '8px 14px',
                        fontSize: '0.82rem',
                        fontWeight: 500,
                        color: isSaved ? '#10B981' : 'var(--text-main, #0F172A)',
                        background: 'transparent',
                        backgroundColor: 'transparent',
                        border: 'none',
                        outline: 'none',
                        boxShadow: 'none',
                        textAlign: 'left',
                        cursor: isSaved ? 'default' : 'pointer',
                        opacity: isSaved ? 0.8 : 1,
                        transition: 'color 0.15s ease',
                      }}
                      onMouseEnter={(e) => {
                        e.currentTarget.style.backgroundColor = 'transparent';
                        if (!isSaved) e.currentTarget.style.color = 'var(--primary, #6366F1)';
                      }}
                      onMouseLeave={(e) => {
                        e.currentTarget.style.backgroundColor = 'transparent';
                        e.currentTarget.style.color = isSaved ? '#10B981' : 'var(--text-main, #0F172A)';
                      }}
                      onClick={() => {
                        if (!isSaved) {
                          onSaveInsight();
                          setIsMenuOpen(false);
                        }
                      }}
                      disabled={isSaved}
                    >
                      <span style={{ width: '18px', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                        {isSaved ? <Check size={14} style={{ color: '#10B981' }} /> : <Save size={14} />}
                      </span>
                      <span style={{ whiteSpace: 'nowrap' }}>{isSaved ? 'Insight saved' : 'Save insight to dashboard'}</span>
                    </button>
                  )}

                  <button
                    type="button"
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'flex-start',
                      gap: '10px',
                      width: '100%',
                      padding: '8px 14px',
                      fontSize: '0.82rem',
                      fontWeight: 500,
                      color: 'var(--text-main, #0F172A)',
                      background: 'transparent',
                      backgroundColor: 'transparent',
                      border: 'none',
                      outline: 'none',
                      boxShadow: 'none',
                      textAlign: 'left',
                      cursor: 'pointer',
                      transition: 'color 0.15s ease',
                    }}
                    onMouseEnter={(e) => {
                      e.currentTarget.style.backgroundColor = 'transparent';
                      e.currentTarget.style.color = 'var(--primary, #6366F1)';
                    }}
                    onMouseLeave={(e) => {
                      e.currentTarget.style.backgroundColor = 'transparent';
                      e.currentTarget.style.color = 'var(--text-main, #0F172A)';
                    }}
                    onClick={() => {
                      if (onDownloadCSV) {
                        onDownloadCSV();
                      } else {
                        handleExportCSV();
                      }
                      setIsMenuOpen(false);
                    }}
                  >
                    <span style={{ width: '18px', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                      <Download size={14} />
                    </span>
                    <span style={{ whiteSpace: 'nowrap' }}>Download CSV</span>
                  </button>

                  <button
                    type="button"
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'flex-start',
                      gap: '10px',
                      width: '100%',
                      padding: '8px 14px',
                      fontSize: '0.82rem',
                      fontWeight: 500,
                      color: 'var(--text-main, #0F172A)',
                      background: 'transparent',
                      backgroundColor: 'transparent',
                      border: 'none',
                      outline: 'none',
                      boxShadow: 'none',
                      textAlign: 'left',
                      cursor: 'pointer',
                      transition: 'color 0.15s ease',
                    }}
                    onMouseEnter={(e) => {
                      e.currentTarget.style.backgroundColor = 'transparent';
                      e.currentTarget.style.color = 'var(--primary, #6366F1)';
                    }}
                    onMouseLeave={(e) => {
                      e.currentTarget.style.backgroundColor = 'transparent';
                      e.currentTarget.style.color = 'var(--text-main, #0F172A)';
                    }}
                    onClick={() => {
                      handleExportPNG();
                      setIsMenuOpen(false);
                    }}
                  >
                    <span style={{ width: '18px', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                      <ImageIcon size={14} />
                    </span>
                    <span style={{ whiteSpace: 'nowrap' }}>Download PNG image</span>
                  </button>

                  <button
                    type="button"
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'flex-start',
                      gap: '10px',
                      width: '100%',
                      padding: '8px 14px',
                      fontSize: '0.82rem',
                      fontWeight: 500,
                      color: 'var(--text-main, #0F172A)',
                      background: 'transparent',
                      backgroundColor: 'transparent',
                      border: 'none',
                      outline: 'none',
                      boxShadow: 'none',
                      textAlign: 'left',
                      cursor: 'pointer',
                      transition: 'color 0.15s ease',
                    }}
                    onMouseEnter={(e) => {
                      e.currentTarget.style.backgroundColor = 'transparent';
                      e.currentTarget.style.color = 'var(--primary, #6366F1)';
                    }}
                    onMouseLeave={(e) => {
                      e.currentTarget.style.backgroundColor = 'transparent';
                      e.currentTarget.style.color = 'var(--text-main, #0F172A)';
                    }}
                    onClick={() => {
                      handleExportCSV();
                      setIsMenuOpen(false);
                    }}
                  >
                    <span style={{ width: '18px', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                      <FileSpreadsheet size={14} />
                    </span>
                    <span style={{ whiteSpace: 'nowrap' }}>Export CSV</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Chart Canvas Area */}
      <div style={{ flex: 1, minHeight: 0, width: '100%' }}>
        <ReactECharts
          ref={echartsRef}
          option={selectedOption}
          style={{ width: '100%', height: '100%' }}
          opts={{ renderer: 'svg' }}
          notMerge={true}
          lazyUpdate={true}
          onEvents={onPointClick ? {
            click: (params: any) => {
              onPointClick({
                category: params.name || params.axisValueLabel,
                value: params.value,
                seriesName: params.seriesName
              });
            }
          } : undefined}
        />
      </div>
    </div>
  );
};
