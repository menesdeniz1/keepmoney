import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ApiHatasi } from '../api/istemci'
import SorguHatasi from '../bilesenler/SorguHatasi'

describe('SorguHatasi', () => {
  it('başlığı ve hatanın anlaşılır açıklamasını gösterir', () => {
    render(
      <SorguHatasi
        hata={new ApiHatasi('İstek başarısız (502)', 502)}
        onTekrar={() => {}}
        baslik="Setler yüklenemedi."
      />,
    )
    expect(screen.getByRole('alert').textContent).toContain('Setler yüklenemedi.')
    expect(screen.getByRole('alert').textContent).toContain('Sunucu şu an yanıt veremiyor.')
  })

  it('"Tekrar dene" yeniden çekmeyi tetikler', () => {
    const tekrar = vi.fn()
    render(<SorguHatasi hata={new TypeError('Failed to fetch')} onTekrar={tekrar} />)
    fireEvent.click(screen.getByRole('button', { name: 'Tekrar dene' }))
    expect(tekrar).toHaveBeenCalledTimes(1)
  })

  it('yeniden denerken düğme kilitli', () => {
    render(<SorguHatasi hata={null} onTekrar={() => {}} bekliyor />)
    const dugme = screen.getByRole('button', { name: 'Deneniyor…' }) as HTMLButtonElement
    expect(dugme.disabled).toBe(true)
  })
})
